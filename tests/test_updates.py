import json
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import updates
from update_ui import UpdateCenter


@pytest.fixture
def release(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "PREFERENCE", tmp_path/"ignore.txt")
    monkeypatch.setattr(updates, "VERSION", "1.9.0")
    return dict(version="1.10.0", date="2026-12-21", notes="Yeni işlev", code="print(123)")


def test_skip_only_one_version(release):
    assert updates.eligible(updates.validate(release))
    updates.decline(release["version"])
    assert not updates.eligible(release)
    assert updates.eligible(release, True)
    assert updates.eligible(dict(release, version="1.10.1"))
    assert not updates.eligible(dict(release, version="1.9.0"), True)
    assert not updates.eligible(dict(release, version="1.0.0"), True)


@pytest.mark.parametrize("value",["1.0","v2",None,"1.2.03","https://example.com","2.0.1/../"])
def test_bad_version(value):
    with pytest.raises(ValueError):
        updates.version(value)


def test_project_notes():
    notes=json.loads((Path(updates.__file__).parent/"release_notes.json").read_text("utf8"))
    assert updates.VERSION==notes["version"]
    assert updates.validate(dict(notes,date="2026-12-21"))


def test_ui_choices(release, tk_session):
    root=tk.Toplevel(tk_session)
    root.withdraw()
    try:
        ui=SimpleNamespace(root=root, local_only=False,write_log=Mock(),write_debug=Mock())
        center=UpdateCenter(ui, updates)
        center.show(release)
        center.later_button.invoke()
        assert not center.window and updates.eligible(release)
        center.show(release)
        center.decline_button.invoke()
        assert not center.window and not updates.eligible(release)
        assert updates.eligible(release,True)
    finally:
        root.destroy()


def test_automatic_check_in_local_mode_is_silent():
    ui=Mock(local_only=True)
    source=Mock()
    center=UpdateCenter(ui,source)
    center.check()
    source.check.assert_not_called()
    ui.write_log.assert_not_called()


def test_oversize_metadata(monkeypatch):
    from contextlib import nullcontext
    response=SimpleNamespace(status_code=200,iter_content=lambda _: iter([bytes(524289)]))
    monkeypatch.setattr(updates.requests,"get",lambda *a,**k:nullcontext(response))
    with pytest.raises(ValueError,match="çok büyük"):
        updates.read_metadata()


def github_response(data):
    import hashlib
    return {"tag_name":"dex-1.10.0","published_at":"2026-12-21T12:00:00Z",
            "body":"Yama notu"+updates.MARKER+"print(123)",
            "assets":[{"name":"Dex-Setup.exe","state":"uploaded","size":len(data),
                       "digest":"sha256:"+hashlib.sha256(data).hexdigest(),
                       "browser_download_url":updates.asset_url("1.10.0")}]}


def test_read_verified_release(release,monkeypatch):
    info=github_response(b"bytes")
    monkeypatch.setattr(updates,"read_metadata",lambda:info)
    new=updates.check()
    assert new["code"]=="print(123)" and new["notes"]=="Yama notu"
    updates.decline(new["version"])
    assert not updates.check()
    assert updates.check(True)==new
    info["assets"][0]["browser_download_url"]="https://example.org/evil.exe"
    with pytest.raises(ValueError):
        updates.check(True)


@pytest.mark.parametrize("payload",[b"abc",b"xyz",b"a",b"abcdef"])
def test_download_integrity(release,tmp_path,monkeypatch,payload):
    from contextlib import nullcontext
    monkeypatch.setattr(updates,"read_metadata",lambda:github_response(b"abc"))
    stream=SimpleNamespace(status_code=200,is_redirect=False,iter_content=lambda _:iter([payload]))
    monkeypatch.setattr(updates.requests,"get",lambda *a,**k:nullcontext(stream))
    if payload==b"abc":
        assert updates.download(updates.check(),lambda _:None,tmp_path).read_bytes()==payload
    else:
        with pytest.raises(ValueError):
            updates.download(updates.check(),lambda _:None,tmp_path)


def test_reject_untrusted_redirect(release,tmp_path,monkeypatch):
    from contextlib import nullcontext
    monkeypatch.setattr(updates,"read_metadata",lambda:github_response(b"abc"))
    stream=SimpleNamespace(is_redirect=True,headers={"Location":"https://example.org/file"})
    monkeypatch.setattr(updates.requests,"get",lambda *a,**k:nullcontext(stream))
    with pytest.raises(ValueError):
        updates.download(updates.check(),lambda _:None,tmp_path)


def test_user_acceptance_starts_installer_after_check(release,tmp_path,monkeypatch, tk_session):
    from contextlib import nullcontext
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    monkeypatch.setattr(updates,"installed",lambda:True)
    monkeypatch.setattr(updates,"read_metadata",lambda:github_response(b"abc"))
    stream=SimpleNamespace(status_code=200,is_redirect=False,iter_content=lambda _:iter([b"abc"]))
    monkeypatch.setattr(updates.requests,"get",lambda *a,**k:nullcontext(stream))
    launch=Mock()
    monkeypatch.setattr(updates.subprocess,"Popen",launch)
    root=tk.Toplevel(tk_session)
    root.withdraw()
    try:
        ui=SimpleNamespace(root=root,local_only=False,write_log=Mock(),write_debug=Mock(),_shutdown=Mock())
        center=UpdateCenter(ui,updates)
        center.check()
        until=time.monotonic()+4
        while not center.window and time.monotonic()<until:
            root.update()
        launch.assert_not_called()
        center.accept_button.invoke()
        while not ui._shutdown.called and time.monotonic()<until:
            root.update()
        ui._shutdown.assert_called_once()
        assert launch.call_args.args[0][1]=="--update"
        assert Path(launch.call_args.args[0][0]).read_bytes()==b"abc"
    finally:
        root.destroy()
