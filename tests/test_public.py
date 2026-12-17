import json
import sys
import pytest
import app_config


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_secret_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config, "CONFIG_DIR", tmp_path)
    path = tmp_path / "api_keys.json"
    monkeypatch.setattr(app_config, "CONFIG_PATH", path)
    assert not app_config.has_gemini_api_key()
    app_config.save_app_config({"gemini_api_key":"dummy-secret", "youtube_api_key":"dummy-video"})
    app_config.save_app_config({"local_only":True})
    assert "dummy-" not in path.read_text()
    assert app_config.load_app_config()["gemini_api_key"] == "dummy-secret"
    assert app_config.load_app_config()["youtube_api_key"] == "dummy-video"
    assert app_config.load_app_config()["local_only"]
    path.write_text(json.dumps({"gemini_api_key":"dpapi:bad"}))
    assert not app_config.has_gemini_api_key()


def test_terminal_reject(monkeypatch):
    import ctypes
    from actions.shell import shell_run
    monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", lambda *args: 7)
    assert "iptal" in shell_run("echo test")
