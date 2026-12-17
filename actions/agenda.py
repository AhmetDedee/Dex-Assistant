"""Dex's own agenda. Times are stored in local wall-clock time."""
from contextlib import contextmanager, closing
from datetime import datetime, timedelta
import sqlite3

from app_paths import APP_DIR

DATABASE = APP_DIR / "memory" / "agenda.sqlite3"


@contextmanager
def database():
    DATABASE.parent.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
            start TEXT, finish TEXT, notes TEXT, place TEXT, group_name TEXT,
            priority TEXT, all_day INTEGER, notified INTEGER DEFAULT 0
        )""")
        yield db


def timestamp(value):
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt.isoformat(timespec="seconds")


def add(kind, title, start, finish="", notes="", place="", group="", priority="", all_day=False):
    if not title.strip() or (kind == "event" and not start):
        return "Başlık ve etkinlik başlangıcı gerekli."
    start, finish = timestamp(start), timestamp(finish)
    if finish and finish <= start:
        return "Bitiş başlangıçtan sonra olmalı. Kayıt eklenmedi."
    with database() as db:
        db.execute("""INSERT INTO entries
            (kind,title,start,finish,notes,place,group_name,priority,all_day)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (kind, title.strip(), start, finish, notes, place, group, priority, all_day))
    return f"Dex ajandasına kaydedildi. {title} {(start or '')[:16].replace('T', ' ')}".strip()


def listing(kind, query, limit, group=""):
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day = timedelta(days=1)
    ranges = {"today": (today, today + day), "tomorrow": (today + day, today + 2*day),
              "week": (today, today + 7*day), "overdue": (None, now), "all": (None, None)}
    low, high = ranges.get(query, (now, None))
    clauses = ["kind=?"]
    args = [kind]
    for condition, value in (("group_name=?", group), ("start>=?", low), ("start<?", high)):
        if value:
            clauses.append(condition)
            args.append(value.isoformat(timespec="seconds") if isinstance(value, datetime) else value)
    args.append(1 if query == "next" else min(max(limit, 1), 50))
    with database() as db:
        rows = db.execute("SELECT start,title,place,notes FROM entries WHERE " +
                          " AND ".join(clauses) + " ORDER BY start,id LIMIT ?", args).fetchall()
    return "\n".join(" · ".join(filter(None, [(date or "")[:16].replace("T", " "), title, place, notes]))
                     for date, title, place, notes in rows) or "Dex ajandasında eşleşen kayıt yok."


def due():
    with database() as db:
        rows = db.execute("""UPDATE entries SET notified=1 WHERE kind='reminder'
            AND notified=0 AND start<=? RETURNING title""",
            (datetime.now().isoformat(timespec="seconds"),)).fetchall()
    return [title for title, in rows]
