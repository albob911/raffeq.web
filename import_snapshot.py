"""Provision an isolated local site from a stopped, verified bot snapshot."""
import argparse
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from store import LOCAL_SITE, ROOT, connect, verify


def provision(source, instance_id, target=LOCAL_SITE):
    if not re.fullmatch("[0-9a-f]{12}", instance_id):
        raise ValueError("Invalid storage ID")
    for suffix in ("-wal", "-journal"):
        sidecar = Path(str(source) + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("Export a consistent backup before importing.")
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as snapshot:
        snapshot.execute("PRAGMA trusted_schema=OFF")
        verify(snapshot)
        if snapshot.execute("SELECT value FROM bot_storage WHERE key='instance'").fetchone() != (instance_id,):
            raise ValueError("Unexpected storage ID")
        students = snapshot.execute("SELECT id,grade,plan,expiry,banned,points FROM students").fetchall()
        payments = snapshot.execute("SELECT id,student,plan,reference,status FROM payments").fetchall()
    if not students:
        raise ValueError("Empty student database")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(exist_ok=False)
    with closing(connect(target)) as db, db:
        db.executescript("""BEGIN IMMEDIATE;
            CREATE TABLE students(id INTEGER PRIMARY KEY, grade TEXT,
                plan TEXT NOT NULL DEFAULT 'free', expiry REAL NOT NULL DEFAULT 0,
                banned INTEGER NOT NULL DEFAULT 0, points INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE payments(id INTEGER PRIMARY KEY, student INTEGER NOT NULL,
                plan TEXT NOT NULL, reference TEXT NOT NULL UNIQUE, status TEXT NOT NULL);
        """ + (ROOT / "schema.sql").read_text(encoding="utf-8"))
        db.executemany("INSERT INTO students VALUES (?,?,?,?,?,?)", students)
        db.executemany("INSERT INTO payments VALUES (?,?,?,?,?)", payments)
        verify(db)
    return len(students)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("instance")
    args = parser.parse_args()
    print("Local accounts imported:", provision(args.source, args.instance))
