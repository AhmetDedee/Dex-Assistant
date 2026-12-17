import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import actions.prayer_times as prayer_times


def test_prayer_times_use_same_day_cache_without_network(monkeypatch, tmp_path):
    monkeypatch.setattr(
        prayer_times,
        "_PRAYER_CACHE_FILE",
        tmp_path / "prayer_times.json",
    )
    monkeypatch.setattr(
        prayer_times,
        "get_current_location",
        lambda: ("Kocaeli", "Turkey"),
    )
    monkeypatch.setattr(
        prayer_times.requests,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("cached prayer times should avoid network access")
        ),
    )
    today = prayer_times.datetime.date.today()
    expected = {
        "imsak": "05:10",
        "sunrise": "06:35",
        "dhuhr": "12:45",
        "asr": "16:00",
        "maghrib": "18:50",
        "isha": "20:15",
        "city": "Kocaeli",
    }
    prayer_times._write_prayer_cache(
        today,
        "Kocaeli",
        "Turkey",
        {key: value for key, value in expected.items() if key != "city"},
    )

    assert prayer_times.get_prayer_times() == expected


def test_network_failure_returns_a_short_safe_message(monkeypatch, tmp_path):
    monkeypatch.setattr(
        prayer_times,
        "_PRAYER_CACHE_FILE",
        tmp_path / "missing-cache.json",
    )
    monkeypatch.setattr(
        prayer_times,
        "get_current_location",
        lambda: ("Kocaeli", "Turkey"),
    )
    monkeypatch.setattr(
        prayer_times.requests,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            prayer_times.requests.ConnectionError(
                "private internal URL details must not reach UI"
            )
        ),
    )

    result = prayer_times.get_prayer_times()

    assert result == {
        "error": "Namaz saatleri için internet bağlantısı gerekli.",
    }
    assert "private" not in str(result)
