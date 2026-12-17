"""Closing-time alerts use Dex's daily timetable, independent of the live session."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import math
import sqlite3

from actions.prayer_times import get_prayer_times
from app_paths import APP_DIR


# The previous night's prayer ends at today's first dawn.
END_TIMES = (("Yatsı", "imsak"), ("Sabah", "sunrise"), ("Öğle", "asr"),
             ("İkindi", "maghrib"), ("Akşam", "isha"))


def closing_alert(now, times):
    for name, key in END_TIMES:
        try:
            clock = datetime.strptime(times[key], "%H:%M").time()
        except (KeyError, TypeError, ValueError):
            continue
        end = datetime.combine(now.date(), clock)
        seconds = (end - now).total_seconds()
        if 0 < seconds <= 600:
            return name, end, math.ceil(seconds / 60)
    return None


class PrayerAlerts:
    def __init__(self, database=None):
        self.path = database or APP_DIR / "memory" / "prayer.sqlite3"
        self.day = None
        self.times = {}
        self.refresh_at = datetime.min
        self.last_alert = None

    def _db(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        db = sqlite3.connect(self.path)
        db.execute("CREATE TABLE IF NOT EXISTS timetable (day TEXT PRIMARY KEY, times TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS shown (day TEXT, name TEXT, PRIMARY KEY(day,name))")
        return db

    def check(self, online, paused=False, now=None):
        now = now or datetime.now()
        day = now.date().isoformat()
        if self.day != day:
            with closing(self._db()) as db, db:
                row = db.execute("SELECT times FROM timetable WHERE day=?", (day,)).fetchone()
                self.times = json.loads(row[0]) if row else {}
                db.execute("DELETE FROM timetable WHERE day < ?", (day,))
                db.execute("DELETE FROM shown WHERE day < ?", (day,))
            self.day = day
            self.refresh_at = datetime.min

        if online and now >= self.refresh_at:
            self.refresh_at = now + timedelta(minutes=5)
            fresh = get_prayer_times()
            if all(fresh.get(key) for _, key in END_TIMES):
                self.times = {key: fresh[key] for _, key in END_TIMES}
                with closing(self._db()) as db, db:
                    db.execute("INSERT OR REPLACE INTO timetable VALUES (?,?)",
                               (day, json.dumps(self.times)))
                self.refresh_at = now + timedelta(minutes=5)

        alert = closing_alert(now, self.times)
        if paused or not alert:
            return None
        name, end, minutes = alert
        if end == self.last_alert:
            return None
        with closing(self._db()) as db, db:
            inserted = db.execute("INSERT OR IGNORE INTO shown VALUES (?,?)", (day, name)).rowcount
        self.last_alert = end
        if inserted:
            return name, minutes
        return None
