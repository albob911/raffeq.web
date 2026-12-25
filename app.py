import os
import re
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from threading import Lock
from urllib.parse import urlsplit

from flask import Flask, Response, abort, g, jsonify, render_template, request, session
from waitress import serve

import security
from login_codes import Challenges, send_code
from management import owner, audit, is_admin, disabled_methods, lock_reviewer
from research import research
from store import LEGACY, LOCAL_SITE, METHODS, PRODUCTS, ROOT, connect, decide, display_points, initialize, settings


def create(origin=None, path=None, demo_port=8080, *, local_bot=False):
    if local_bot and origin:
        raise ValueError('Local bot mode is loopback-only')
    demo = not origin and not local_bot
    origin = origin or f"http://127.0.0.1:{demo_port}"
    if not demo and not local_bot and (not origin.startswith("https://") or urlsplit(origin).path or not urlsplit(origin).hostname):
        raise ValueError("Expected HTTPS origin without trailing slash")
    token, admins, owner_id = ("", {2}, 4) if demo else settings()
    (ROOT / "instance").mkdir(exist_ok=True)
    database = path or (ROOT / "instance" / "demo.sqlite3" if demo else LEGACY)
    if local_bot and path is None:
        database = LOCAL_SITE
    # Avoid opening or changing the shared database before local authentication.
    initialized = not local_bot
    if initialized:
        initialize(database, demo)
    init_lock = Lock()
    app = Flask(__name__)
    app.register_blueprint(owner)
    app.register_blueprint(research)
    app.config["DEMO_MODE"] = demo
    app.config.update(SECRET_KEY=secrets.token_bytes(32), MAX_CONTENT_LENGTH=8*1024*1024,
                      SESSION_COOKIE_SECURE=not (demo or local_bot), SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=3600,
                      SESSION_REFRESH_EACH_REQUEST=False, SESSION_COOKIE_NAME=f"demo_{demo_port}" if demo else (f"nazrtak_site_{demo_port}" if local_bot else "nazrtak"))
    challenges = Challenges()
    limits = defaultdict(deque)
    lock = Lock()

    @app.before_request
    def guard():
        if (demo or local_bot) and request.host != urlsplit(origin).netloc:
            abort(403)
        if not request.path.startswith("/api/"):
            return
        if request.method == "POST":
            if request.headers.get("Origin") != origin or request.headers.get("X-Nazrtak") != "1":
                abort(403)
            with lock:
                key = (session.get("uid", request.remote_addr), request.endpoint)
                queue = limits[key]
                now = time.monotonic()
                while queue and queue[0] < now - 60:
                    queue.popleft()
                if len(queue) >= (3 if request.endpoint == "research.coach" else 20):
                    abort(429)
                queue.append(now)
        g.now = int(time.time())
        if request.endpoint in ("login","request_code","logout"):
            return
        g.uid = session.get("uid")
        if not g.uid:
            abort(401)
        g.db = connect(database)
        g.defaults, g.owner_id = admins, owner_id
        g.admin = is_admin(g.uid)
        g.student = g.db.execute("SELECT * FROM students WHERE id=?", (g.uid,)).fetchone()
        if not g.student or g.student["banned"]:
            abort(403)

    @app.teardown_request
    def close(error):
        if "db" in g:
            g.db.close()

    @app.after_request
    def headers(response):
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; "
                                       "form-action 'self'; frame-ancestors 'self' https://web.telegram.org",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()"
        })
        return response

    @app.errorhandler(sqlite3.IntegrityError)
    def duplicate(error):
        return jsonify(error="الطلب أو الإيصال أو رقم العملية مسجّل قبل كده."), 409

    @app.errorhandler(sqlite3.OperationalError)
    def unavailable(error):
        app.logger.error("SQLite error %s", getattr(error, "sqlite_errorname", "unknown"))
        return jsonify(error="تعذّر الوصول للبيانات. حاول بعد شوية."), 503

    @app.get("/")
    def home():
        return render_template("index.html", demo=demo, local_bot=local_bot, products=PRODUCTS,
                               methods=METHODS, signed_in=bool(session.get("uid")))

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.post("/api/code")
    def request_code():
        raw_id = request.form.get("uid", "").strip()
        if not re.fullmatch(r"[1-9][0-9]{0,15}",raw_id) or int(raw_id)>=2**52:
            abort(400)
        uid = int(raw_id)
        if demo and uid not in (1,2,3,4,5):
            return jsonify(error="استخدم رقم حساب تجريبي من 1 إلى 5."),400
        key, code = challenges.issue(uid,demo)
        if not demo:
            delivery = send_code(settings()[0] if local_bot else token,uid,code)
            if delivery is not True:
                challenges.cancel(key)
                if delivery == "unauthorized":
                    return jsonify(error="تعذّر الاتصال بحساب البوت. محتاجين تحديث مفتاح تيليجرام."),503
                return jsonify(error="تعذّر إرسال الرمز. افتح البوت واضغط Start وراجع رقم الحساب."),503
        session.clear()
        session["challenge"] = key
        return jsonify(demo_code=code) if demo else jsonify(ok=True)

    @app.post("/api/login")
    def login():
        nonlocal initialized
        if "code" in request.form:
            uid = challenges.verify(session.get("challenge"),request.form["code"].strip())
        elif not demo and not local_bot:
            raw = request.form.get("data", "")
            if len(raw) > 8192:
                abort(400)
            uid, signature = security.telegram(raw, token, g.now)
            g.db = connect(database)
            g.db.execute("DELETE FROM web_login WHERE expires<?", (g.now,))
            g.db.execute("INSERT INTO web_login VALUES (?,?)", (signature, g.now+300))
        else:
            abort(401)
        if not initialized:
            with init_lock:
                if not initialized:
                    initialize(database, False)
                    initialized = True
        if "db" not in g:
            g.db = connect(database)
        g.db.execute("INSERT OR IGNORE INTO students(id) VALUES (?)", (uid,))
        banned = g.db.execute("SELECT banned FROM students WHERE id=?", (uid,)).fetchone()[0]
        g.db.commit()
        if banned:
            return jsonify(error="الحساب محظور. تواصل مع مطوّري نظرتك."),403
        session.clear()
        session.permanent = True
        session["uid"] = uid
        return jsonify(ok=True)

    @app.get("/api/me")
    def me():
        student = dict(g.student)
        student["points"] = display_points(student["points"])
        if student["expiry"] <= g.now:
            student["plan"] = "free"
        def rows(query, *args):
            return [dict(r) for r in g.db.execute(query, args)]
        orders = rows("""SELECT id,product,amount,topic,method,reference,status,created,reviewed,delivered
                      FROM web_orders WHERE student=? ORDER BY id DESC""", g.uid)
        queue = rows("""SELECT * FROM web_orders WHERE status='pending'
                     OR (status='approved' AND product='research') ORDER BY id""") if g.admin else []
        return jsonify(student={k:student[k] for k in ("id","grade","plan","expiry","points")},
                       owner=g.uid==owner_id, paused=disabled_methods(),
                       orders=orders, queue=queue, admin=g.admin,
                       history=rows("SELECT plan,status FROM payments WHERE student=? ORDER BY rowid DESC",g.uid),
                       tasks=rows("SELECT id,title,done FROM web_tasks WHERE student=? ORDER BY id DESC",g.uid))

    @app.post("/api/grade")
    def grade():
        grade = request.form.get("grade")
        if grade not in ("g2","g3") or g.student["grade"]:
            abort(400)
        if not g.db.execute("UPDATE students SET grade=? WHERE id=? AND grade IS NULL", (grade,g.uid)).rowcount:
            abort(409)
        g.db.commit()
        return jsonify(ok=True)

    @app.post("/api/tasks")
    def tasks():
        title = request.form.get("title","").strip()
        if 0 < len(title) <= 120:
            g.db.execute("INSERT INTO web_tasks(student,title) VALUES (?,?)",(g.uid,title))
        elif request.form.get("id",type=int):
            g.db.execute("UPDATE web_tasks SET done=1-done WHERE id=? AND student=?",
                         (request.form["id"],g.uid))
        else:
            abort(400)
        g.db.commit()
        return jsonify(ok=True)

    @app.post("/api/orders")
    def order():
        product = request.form.get("product")
        method = request.form.get("method")
        ref = request.form.get("reference","").strip().upper()
        topic = request.form.get("topic","").strip() if product == "research" else ""
        if product not in PRODUCTS or method not in METHODS or not re.fullmatch("[A-Z0-9-]{5,64}",ref):
            abort(400)
        if product == "research":
            if g.student["grade"] != "g2" or not 4 <= len(topic) <= 300:
                abort(400)
        elif g.student["expiry"] > g.now and product != g.student["plan"]:
            abort(409)
        content,digest = security.receipt(request.files.get("receipt"))
        g.db.execute("BEGIN IMMEDIATE")
        if method in disabled_methods():
            return jsonify(error="وسيلة الدفع متوقفة. لو حوّلت بالفعل تواصل مع المطور برقم العملية."),409
        if g.db.execute("SELECT 1 FROM payments WHERE reference=?", (ref,)).fetchone():
            abort(409)
        oid = g.db.execute("""INSERT INTO web_orders(student,product,amount,topic,method,reference,digest,created)
                            VALUES (?,?,?,?,?,?,?,?)""",
                           (g.uid,product,PRODUCTS[product][1],topic,method,ref,digest,g.now)).lastrowid
        g.db.execute("INSERT INTO web_files VALUES (?,'receipt',?)",(oid,content))
        g.db.commit()
        return jsonify(id=oid),201

    @app.post("/api/orders/<int:oid>/<action>")
    def review(oid,action):
        if not g.admin:
            abort(403)
        if action in ("approved","rejected"):
            lock_reviewer()
            decide(g.db,oid,g.uid,action,g.now)
        elif action == "deliver":
            data = security.document(request.files.get("pdf"))
            lock_reviewer()
            changed = g.db.execute("""UPDATE web_orders SET status='ready',delivered=?,uploader=?
                                   WHERE id=? AND status='approved' AND product='research' AND student!=?""",
                                   (g.now,g.uid,oid,g.uid))
            if not changed.rowcount:
                abort(409)
            g.db.execute("INSERT INTO web_files VALUES (?,'pdf',?)",(oid,data))
        else:
            abort(404)
        audit(action,oid)
        g.db.commit()
        return jsonify(ok=True)

    @app.get("/api/files/<int:oid>/<kind>")
    def download(oid,kind):
        if kind not in ("receipt","pdf") or (kind=="receipt" and not g.admin):
            abort(403)
        row = g.db.execute("""SELECT content FROM web_files f JOIN web_orders o ON o.id=f.order_id
                           WHERE o.id=? AND f.kind=? AND (o.student=? OR ?)""",
                           (oid,kind,g.uid,g.admin)).fetchone()
        if not row:
            abort(404)
        if kind == "pdf":
            return Response(row[0],mimetype="application/pdf",
                            headers={"Content-Disposition":f"attachment; filename=nazrtak-{oid}.pdf"})
        return Response(row[0],mimetype="image/jpeg")

    return app


if __name__ == "__main__":
    origin = os.getenv("NAZRTAK_ORIGIN")
    port = 8080 if origin else 8084
    serve(create(origin,demo_port=port),host="127.0.0.1",port=port,
          max_request_body_size=9*1024*1024,threads=6)
