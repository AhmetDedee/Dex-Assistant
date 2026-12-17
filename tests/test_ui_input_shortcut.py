import sys
import queue
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ui as ui_module
from ui import DexUI


class FakeRoot:
    def __init__(self):
        self.callback = None
        self.cancelled = []

    def after(self, delay, callback):
        self.callback = callback
        return "pending-submit"

    def after_cancel(self, job):
        self.cancelled.append(job)


class FakeEntry:
    def __init__(self, value):
        self.value = value
        self.cursor = len(value)

    def index(self, _index):
        return self.cursor

    def get(self):
        return self.value

    def delete(self, start, end):
        self.value = self.value[:start] + self.value[end:]
        self.cursor = start


def _make_ui(value):
    submitted = []
    ui = SimpleNamespace(
        root=FakeRoot(),
        _input_entry=FakeEntry(value),
        _input_submit_job=None,
        _last_input_minus_time=-1.0,
        _on_input_submit=lambda: submitted.append(True),
    )
    ui._submit_pending_input = lambda: DexUI._submit_pending_input(ui)
    return ui, submitted


def test_minus_then_enter_submits_without_trailing_dash():
    ui, submitted = _make_ui("Bana kod yaz-")
    ui._last_input_minus_time = time.monotonic()

    result = DexUI._on_input_enter(ui)

    assert result == "break"
    assert ui._input_entry.value == "Bana kod yaz"
    assert submitted == [True]


def test_enter_then_minus_submits_and_suppresses_dash():
    ui, submitted = _make_ui("Bana kod yaz")
    DexUI._on_input_enter(ui)

    result = DexUI._on_input_minus(ui)

    assert result == "break"
    assert ui.root.cancelled == ["pending-submit"]
    assert submitted == [True]


def test_enter_alone_still_submits_after_short_window():
    ui, submitted = _make_ui("Bana kod yaz")
    DexUI._on_input_enter(ui)

    assert submitted == []
    ui.root.callback()
    assert submitted == [True]


def test_global_minus_does_not_solve_screen_while_input_is_focused():
    ui, _ = _make_ui("Bana kod yaz")
    ui.root.focus_get = lambda: ui._input_entry
    solved = []
    ui._solve_screen_question = lambda: solved.append(True)

    DexUI._handle_global_minus(ui)

    assert solved == []


def test_global_minus_solves_screen_when_input_is_not_focused():
    ui, _ = _make_ui("Bana kod yaz")
    ui.root.focus_get = lambda: None
    solved = []
    ui._solve_screen_question = lambda: solved.append(True)

    DexUI._handle_global_minus(ui)

    assert solved == [True]


def test_finishing_log_typing_does_not_reset_thinking_state():
    ui = SimpleNamespace(
        typing_queue=deque(),
        is_typing=True,
        _dex_state="THINKING",
        speaking=False,
    )

    DexUI._start_typing(ui)

    assert ui.is_typing is False
    assert ui._dex_state == "THINKING"


def test_ctrl_comma_is_registered_as_a_non_repeating_global_hotkey():
    registrations = []
    user32 = SimpleNamespace(
        RegisterHotKey=lambda *args: registrations.append(args) or 1
    )

    registered = DexUI._register_inline_write_hotkeys(user32)
    base = ui_module.INLINE_WRITE_HOTKEY_ID
    modifiers = ui_module.MOD_CONTROL | ui_module.MOD_NOREPEAT
    assert registered == {base: 0xBC, base + 1: 0x6E}
    assert registrations == [(None, base, modifiers, 0xBC), (None, base + 1, modifiers, 0x6E)]


def test_numpad_still_available_if_main_comma_is_taken():
    user32 = SimpleNamespace(RegisterHotKey=lambda *args: args[-1] == 0x6E)
    assert DexUI._register_inline_write_hotkeys(user32) == {ui_module.INLINE_WRITE_HOTKEY_ID + 1: 0x6E}


def test_global_keyboard_events_are_dispatched_by_the_ui_loop():
    ui = object.__new__(DexUI)
    ui._global_keyboard_events = queue.Queue()
    ui._global_keyboard_events.put(("log", "hotkey ready"))
    ui._global_keyboard_events.put(("inline_write", 23))
    ui._global_keyboard_events.put(("minus", None))
    ui.root = FakeRoot()
    ui.write_log = Mock()
    ui._handle_global_inline_write = Mock()
    ui._handle_global_minus = Mock()

    DexUI._poll_global_keyboard_events(ui)

    ui.write_log.assert_called_once_with("hotkey ready")
    ui._handle_global_inline_write.assert_called_once_with(23)
    ui._handle_global_minus.assert_called_once_with()
    assert callable(ui.root.callback)
