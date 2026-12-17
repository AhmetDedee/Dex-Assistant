"""Local Dex reminders."""
from actions import agenda


def get_reminders(query="upcoming", limit=8, list_name=""):
    return agenda.listing("reminder", query, limit, list_name)


def add_reminder(title, due_iso="", notes="", list_name="", priority="", all_day=False):
    return agenda.add("reminder", title, due_iso, notes=notes, group=list_name,
                      priority=priority, all_day=all_day)
