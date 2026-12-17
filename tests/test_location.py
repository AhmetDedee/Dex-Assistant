import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import actions.location as location


def test_offline_location_uses_a_recent_saved_city(monkeypatch, tmp_path):
    cache_file = tmp_path / "location.json"
    monkeypatch.setattr(location, "_LOCATION_CACHE_FILE", cache_file)
    monkeypatch.setattr(location, "_location_cache", None)
    monkeypatch.setattr(location, "_location_cache_time", 0)
    monkeypatch.setattr(location, "_has_network_route", lambda: False)
    monkeypatch.setattr(location, "get_app_config_value", lambda *_args: "")
    location._write_persistent_location("Kocaeli", "Turkey")

    assert location.get_current_location() == ("Kocaeli", "Turkey")


def test_offline_location_falls_back_without_waiting_on_online_lookups(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(location, "_LOCATION_CACHE_FILE", tmp_path / "missing.json")
    monkeypatch.setattr(location, "_location_cache", None)
    monkeypatch.setattr(location, "_location_cache_time", 0)
    monkeypatch.setattr(location, "_has_network_route", lambda: False)
    monkeypatch.setattr(location, "get_app_config_value", lambda *_args: "")
    monkeypatch.setattr(
        location,
        "_detect_location_from_windows",
        lambda: (_ for _ in ()).throw(AssertionError("must skip online geocoding")),
    )

    assert location.get_current_location() == ("Istanbul", "Turkey")
