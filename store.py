import sqlite3
from pathlib import Path
from contextlib import closing
from flask import abort

ROOT = Path(__file__).resolve().parent
BOT = ROOT.parent / "نظرتك بوت"
LEGACY = BOT / "studybot.sqlite3"
LOCAL_SITE = ROOT / "instance" / "site.sqlite3"


def display_points(units):
    """The bot stores a count of half-points; the HTTP API uses actual points."""
    return units // 2 if units % 2 == 0 else units / 2


def point_units(value):
    whole, _, fraction = value.partition(".")
    if (not whole.isascii() or not whole.isdigit() or len(whole) > 7
            or fraction not in ("", "0", "5") or value.endswith(".")):
        abort(400)
    return int(whole) * 2 + int(fraction == "5")


METHODS = {
    "etisalat": ("اتصالات كاش", "01130879551"),
    "instapay": ("إنستا باي", "abdalrahmansalah989@instapay"),
    "vodafone": ("فودافون كاش", "01028610740"),
}
PRODUCTS = {
    "research": ("بحث تانية بكالوريا", 30),
    "standard": ("العادية", 25),
    "pro": ("برو", 40),
    "teacher": ("المدرسين", 80),
}


def settings():
    allowed = {"TELEGRAM_BOT_TOKEN", "ADMIN_IDS", "OWNER_ID"}
    values = {}
    for line in (BOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        key, _, value = line.partition("=")
        if key.strip() in allowed:
            values[key.strip()] = value.strip().strip("\"'")
    admins = {int(i) for i in values["ADMIN_IDS"].split(",") if i.strip()}
    admins.add(int(values["OWNER_ID"]))
    if not values["TELEGRAM_BOT_TOKEN"] or min(admins) <= 0:
        raise ValueError("Invalid bot settings")
    return values["TELEGRAM_BOT_TOKEN"], admins, int(values["OWNER_ID"])


def connect(path, mode="rw"):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def verify(db):
    db.execute("SELECT id,grade,plan,expiry,banned,points FROM students LIMIT 0")
    db.execute("SELECT student,plan,status,reference FROM payments LIMIT 0")
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise RuntimeError("SQLite integrity check failed")


def initialize(path, demo, backup_dir=None):
    if demo and path.resolve() == LEGACY.resolve():
        raise ValueError("Unsafe demo path")
    with closing(connect(path, "rwc" if demo else "rw")) as db:
        if demo:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, grade TEXT,
             plan TEXT DEFAULT 'free', expiry REAL DEFAULT 0,banned INTEGER DEFAULT 0,points INTEGER DEFAULT 0);
            INSERT OR IGNORE INTO students(id,grade) VALUES (1,'g2'),(2,'g2'),(3,'g3'),(4,'g2');
            CREATE TABLE IF NOT EXISTS payments(student INTEGER,plan TEXT,status TEXT,reference TEXT);
            """)
        verify(db)
        if not demo and not exists(db, "web_orders"):
            backup = (backup_dir or ROOT / "instance") / "before-web.sqlite3"
            backup.touch(exist_ok=False)
            with closing(connect(backup)) as target:
                db.backup(target)
                verify(target)
        db.executescript("BEGIN IMMEDIATE;\n" + (ROOT / "schema.sql").read_text() + "\nCOMMIT;")


def exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def decide(db, oid, reviewer, status, now):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    order = db.execute("SELECT * FROM web_orders WHERE id=? AND status='pending'", (oid,)).fetchone()
    if not order or order["student"] == reviewer:
        abort(409)
    uid, product = order["student"], order["product"]
    if status == "approved":
        student = db.execute("SELECT * FROM students WHERE id=? AND banned=0", (uid,)).fetchone()
        if not student or db.execute("SELECT 1 FROM payments WHERE reference=?", (order["reference"],)).fetchone():
            abort(409)
        if product != "research":
            if student["expiry"] > now and student["plan"] != product:
                abort(409)
            expiry = max(now, student["expiry"]) + 30 * 86400
            db.execute("UPDATE students SET plan=?,expiry=? WHERE id=?", (product, expiry, uid))
            if exists(db, "subscription_events"):
                db.execute("""INSERT INTO subscription_events(student,action,plan,expiry,occurred_at)
                            VALUES (?,'approved',?,?,?)""", (uid, product, expiry, now))
    db.execute("UPDATE web_orders SET status=?,reviewer=?,reviewed=? WHERE id=?",
               (status, reviewer, now, oid))
