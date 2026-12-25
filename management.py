"""Site roles are independent from Telegram bot permissions."""
from flask import Blueprint, abort, g, jsonify, request
from store import METHODS, display_points, exists, point_units

owner = Blueprint("owner", __name__, url_prefix="/api/owner")


def is_admin(uid):
    if uid == g.owner_id:
        return True
    row = g.db.execute("SELECT enabled FROM web_admins WHERE uid=?", (uid,)).fetchone()
    return bool(row[0]) if row else uid in g.defaults


def disabled_methods():
    return [r[0] for r in g.db.execute("SELECT method FROM web_paused")]


def audit(action, target, detail=""):
    g.db.execute("INSERT INTO web_audit(actor,action,target,detail,created) VALUES (?,?,?,?,?)",
                 (g.uid, action, str(target), detail, g.now))


def lock_reviewer():
    g.db.execute("BEGIN IMMEDIATE")
    if not is_admin(g.uid) or not g.db.execute(
            "SELECT 1 FROM students WHERE id=? AND banned=0", (g.uid,)).fetchone():
        abort(403)


@owner.before_request
def private():
    if g.uid != g.owner_id:
        abort(403)


@owner.get("")
def overview():
    term = request.args.get("q", "").strip()
    if term and (not term.isascii() or not term.isdigit() or len(term)>19):
        abort(400)
    page = min(1000000, max(0, request.args.get("page", 0, type=int)))
    def rows(sql, *params):
        return [dict(row) for row in g.db.execute(sql, params)]
    users = rows("""SELECT id,grade,plan,expiry,points,banned FROM students
                  WHERE CAST(id AS TEXT) LIKE ? ORDER BY id LIMIT 21 OFFSET ?""",
                 "%"+term+"%", page*20)
    for user in users:
        user["points"] = display_points(user["points"])
        user["owner"] = user["id"] == g.uid
        user["admin"] = is_admin(user["id"])
        if user["expiry"] <= g.now:
            user["plan"] = "free"
    stats = rows("""SELECT count(*) total,coalesce(sum(banned),0) banned,
                 count(CASE WHEN expiry>? AND plan!='free' THEN 1 END) paid FROM students""",g.now)[0]
    methods = rows("""SELECT method, sum(CASE WHEN status IN ('approved','ready') THEN amount ELSE 0 END) revenue,
                    count(CASE WHEN status='pending' THEN 1 END) waiting FROM web_orders GROUP BY method""")
    admins = g.defaults | {r[0] for r in g.db.execute("SELECT uid FROM web_admins")}
    return jsonify(users=users[:20], more=len(users)>20, stats=stats, methods=methods,
                   admins=sorted(uid for uid in admins if uid!=g.uid and is_admin(uid)),
                   audit=rows("SELECT * FROM web_audit ORDER BY id DESC LIMIT 40"),
                   orders=rows("""SELECT id,student,product,amount,method,reference,status,created,reviewer
                                 FROM web_orders ORDER BY id DESC LIMIT 50"""))


@owner.post("/users/<int:uid>")
def manage(uid):
    if uid == g.owner_id or not 0 < uid < 2**53:
        abort(403)
    action = request.form.get("action")
    value = request.form.get("value","")
    g.db.execute("BEGIN IMMEDIATE")
    student = g.db.execute("SELECT * FROM students WHERE id=?", (uid,)).fetchone()
    if action == "add":
        if student or value not in ("g2","g3"):
            abort(409)
        g.db.execute("INSERT INTO students(id,grade) VALUES (?,?)",(uid,value))
    elif action in ("promote","demote"):
        if action=="promote" and (not student or student["banned"]):
            abort(409)
        g.db.execute("INSERT OR REPLACE INTO web_admins(uid,enabled) VALUES (?,?)",(uid,action=="promote"))
    elif not student:
        abort(404)
    elif action in ("ban","unban"):
        g.db.execute("UPDATE students SET banned=? WHERE id=?",(action=="ban",uid))
        if action=="ban":
            g.db.execute("INSERT OR REPLACE INTO web_admins(uid,enabled) VALUES (?,0)",(uid,))
    elif action=="grade" and value in ("g2","g3"):
        g.db.execute("UPDATE students SET grade=? WHERE id=?",(value,uid))
    elif action=="plan" and value in ("free","standard","pro","teacher"):
        start = max(g.now,student["expiry"]) if student["plan"]==value else g.now
        expiry = 0 if value=="free" else start+30*86400
        g.db.execute("UPDATE students SET plan=?,expiry=? WHERE id=?",(value,expiry,uid))
        if exists(g.db,"subscription_events"):
            g.db.execute("""INSERT INTO subscription_events(student,action,plan,expiry,occurred_at)
                          VALUES (?,?,?,?,?)""",(uid,"revoked" if not expiry else "grant",value,expiry,g.now))
    elif action=="points":
        g.db.execute("UPDATE students SET points=? WHERE id=?",(point_units(value),uid))
    else:
        abort(400)
    audit(action,uid,value if action in ("add","grade","plan","points") else "")
    g.db.commit()
    return jsonify(ok=True)


@owner.post("/methods/<method>")
def method_state(method):
    action=request.form.get("action")
    if method not in METHODS or action not in ("pause","resume"):
        abort(400)
    with g.db:
        if action=="pause":
            g.db.execute("INSERT OR IGNORE INTO web_paused VALUES (?)",(method,))
        else:
            g.db.execute("DELETE FROM web_paused WHERE method=?",(method,))
        audit(action,method)
    return jsonify(ok=True)
