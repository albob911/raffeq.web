CREATE TABLE IF NOT EXISTS web_orders (
 id INTEGER PRIMARY KEY, student INTEGER NOT NULL REFERENCES students(id),
 product TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0), topic TEXT NOT NULL,
 method TEXT NOT NULL, reference TEXT NOT NULL UNIQUE, digest TEXT NOT NULL UNIQUE,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','ready')),
 created INTEGER NOT NULL, reviewer INTEGER, reviewed INTEGER, delivered INTEGER, uploader INTEGER
);
CREATE INDEX IF NOT EXISTS web_student ON web_orders(student,id);
CREATE UNIQUE INDEX IF NOT EXISTS web_pending_plan ON web_orders(student)
 WHERE status='pending' AND product!='research';
CREATE TABLE IF NOT EXISTS web_files (
 order_id INTEGER NOT NULL REFERENCES web_orders(id), kind TEXT NOT NULL, content BLOB NOT NULL,
 PRIMARY KEY(order_id,kind)
);
CREATE TABLE IF NOT EXISTS web_login (signature TEXT PRIMARY KEY, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS web_admins(uid INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS web_paused(method TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS web_audit(
 id INTEGER PRIMARY KEY, actor INTEGER NOT NULL, action TEXT NOT NULL,
 target TEXT NOT NULL, detail TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS web_tasks (
 id INTEGER PRIMARY KEY, student INTEGER NOT NULL REFERENCES students(id), title TEXT NOT NULL,
 done INTEGER NOT NULL DEFAULT 0
);
