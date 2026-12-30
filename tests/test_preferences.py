from types import SimpleNamespace
from unittest.mock import Mock
import pytest

import dex_startup
from actions import session_restore


def test_startup_only_manages_own_shortcut(monkeypatch,tmp_path):
    target = tmp_path/"Dex.exe"
    target.touch()
    path = tmp_path/"Dex.lnk"
    link = SimpleNamespace(TargetPath="",Save=Mock(side_effect=path.touch))
    monkeypatch.setattr(dex_startup,"shortcut",lambda:(path,link))
    monkeypatch.setattr(dex_startup,"executable",lambda:target)
    assert not dex_startup.enabled()
    dex_startup.configure(True)
    assert dex_startup.enabled() and link.WorkingDirectory==str(tmp_path)
    dex_startup.configure(False)
    assert not path.exists()
    link.TargetPath=str(tmp_path/"other.exe")
    path.touch()
    with pytest.raises(OSError):
        dex_startup.configure(False)
    assert path.exists()


@pytest.mark.parametrize("key",["saved_at","saved_at_iso"])
def test_session_date(monkeypatch,key):
    monkeypatch.setattr(session_restore,"load_saved_session_state",lambda:{
        key:"2026-12-16T08:03:55","windows":[{"exe":"opera.exe"}]})
    summary=session_restore.get_session_summary()
    assert "16.12.2026" in summary and "08:03" in summary and "1 uygulama" in summary


def test_settings_tabs_and_escape(monkeypatch, tk_session):
    import tkinter as tk
    import ui
    root=tk.Toplevel(tk_session)
    root.withdraw()
    try:
        monkeypatch.setattr(ui,"load_app_config",lambda:{})
        monkeypatch.setattr(dex_startup,"enabled",lambda:True)
        d=object.__new__(ui.DexUI)
        d.root=root
        d.online=True
        d.local_only=False
        d._settings_open=True
        d._settings_tab="settings"
        d._settings_geometry=dict(btn_x=0,btn_y=0,btn_w=250,btn_h=46)
        d._debug_entries=[]
        d._current_voice=ui.VOICES[0]
        d.setup_frame=None
        d.W,d.H=1024,768
        d.sound=SimpleNamespace(get_volume=lambda:.4,set_volume=Mock())
        d._place_layout_widgets=Mock()
        d._shutdown=Mock()
        d._build_settings_panel()
        d._build_voice_selector(d._audio_page)
        d._build_microphone_selector(d._audio_page)
        d._build_sfx_button(d._audio_page)
        d._build_fx_slider(d._audio_page)
        d._layout_settings_controls()
        for name,button in d._tabs.items():
            button.invoke()
            assert [k for k,page in d._pages.items() if page.place_info()]==[name]
        d._show_setup_ui()
        assert d.api_entry["show"] and d.youtube_api_entry["show"]
        d._escape_settings()
        assert d.setup_frame is None and d._settings_open
        d._escape_settings()
        assert not d._settings_open
        d._shutdown.assert_not_called()
    finally:
        root.destroy()
