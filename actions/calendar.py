"""Local Dex calendar."""
from actions import agenda


def get_calendar_events(query="today", limit=6):
    return agenda.listing("event", query, limit)


def add_calendar_event(title, start_iso, end_iso="", notes="", location="", calendar_name="", all_day=False):
    return agenda.add("event", title, start_iso, end_iso, notes, location, calendar_name, all_day=all_day)


def delete_calendar_event(title, start_iso="", calendar_name="", delete_all_matches=False):
    with agenda.database() as db:
        ids = [row[0] for row in db.execute(
            """SELECT id FROM entries WHERE kind='event' AND title=?
            AND (?='' OR group_name=?) AND (?='' OR start=?)""",
            (title.strip(), calendar_name, calendar_name, start_iso, agenda.timestamp(start_iso)))]
        if not ids:
            return "Eşleşen etkinlik yok."
        if len(ids) > 1 and not delete_all_matches:
            return "Birden fazla etkinlik var. Başlangıç tarihini ve saatini belirtin."
        db.executemany("DELETE FROM entries WHERE id=?", [(i,) for i in ids])
    return f"{len(ids)} etkinlik silindi."
