from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from actions import prayer_alert as alerts
from actions.edge_glow import edge_mask, opacity, PULSES


TIMES = dict(imsak="06:38", sunrise="08:10", dhuhr="13:00",
             asr="15:17", maghrib="17:40", isha="19:07")


def at(clock):
    return datetime.fromisoformat("2026-12-15T" + clock)


@pytest.mark.parametrize("name,clock", [
    ("Yatsı", "06:38"), ("Sabah", "08:10"), ("Öğle", "15:17"),
    ("İkindi", "17:40"), ("Akşam", "19:07")
])
def test_last_ten_minutes_only(name, clock):
    end = at(clock)
    start = end - timedelta(minutes=10)
    assert alerts.closing_alert(start - timedelta(seconds=1), TIMES) is None
    assert alerts.closing_alert(start, TIMES) == (name, end, 10)
    assert alerts.closing_alert(end - timedelta(seconds=1), TIMES) == (name, end, 1)
    assert alerts.closing_alert(end, TIMES) is None


def test_no_morning_warning_before_noon():
    assert alerts.closing_alert(at("12:50"), TIMES) is None


def test_cache_and_repeat_prevention(tmp_path, monkeypatch):
    get_times = Mock(return_value=TIMES)
    monkeypatch.setattr(alerts, "get_prayer_times", get_times)
    path = tmp_path / "prayer.sqlite3"
    scheduler = alerts.PrayerAlerts(path)
    assert scheduler.check(True, now=at("07:15")) is None
    assert scheduler.check(False, paused=True, now=at("08:00")) is None
    assert scheduler.check(False, now=at("08:00")) == ("Sabah", 10)
    assert scheduler.check(False, now=at("08:01")) is None
    again = alerts.PrayerAlerts(path)
    assert again.check(False, now=at("08:05")) is None
    assert again.check(False, now=at("15:07")) == ("Öğle", 10)
    assert again.check(False, now=at("08:00")+timedelta(days=1)) is None
    get_times.assert_called_once()


def test_edge_appearance():
    mask = edge_mask(1920, 1080)
    assert not mask.crop((240, 200, 1680, 880)).getbbox()
    assert 255 > mask.getpixel((0, 540)) > mask.getpixel((30, 540)) > 0
    assert opacity(0) == opacity(1) == 0
    assert opacity(.5) == 255
    assert PULSES == 3
