import threading

from ui import DexUI


def test_pause_callback_runs_synchronously_on_resume():
    callback_threads = []
    ui = object.__new__(DexUI)
    ui.paused = True
    ui._draw_pause_button = lambda: None
    ui.on_pause_toggle = lambda paused: callback_threads.append(
        (paused, threading.get_ident())
    )
    ui.write_log = lambda _text: None
    ui._sync_sound_state = lambda: None

    DexUI._toggle_pause(ui)

    assert ui.paused is False
    assert callback_threads == [(False, threading.get_ident())]
