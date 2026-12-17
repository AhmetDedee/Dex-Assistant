import ctypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import ui


class FakeDragApi:
    def __init__(self, cursor_x, cursor_y, rect=(0, 0, 100, 100)):
        self.cursor_x = cursor_x
        self.cursor_y = cursor_y
        self.rect = rect
        self.positions = []
        self.rect_hwnd = None

    def GetCursorPos(self, point_ptr):
        point = ctypes.cast(
            point_ptr, ctypes.POINTER(ui.wintypes.POINT)
        ).contents
        point.x = self.cursor_x
        point.y = self.cursor_y
        return 1

    def GetWindowRect(self, hwnd, rect_ptr):
        rect = ctypes.cast(
            rect_ptr, ctypes.POINTER(ui.wintypes.RECT)
        ).contents
        rect.left, rect.top, rect.right, rect.bottom = self.rect
        self.rect_hwnd = hwnd.value
        return 1

    def SetWindowPos(self, *args):
        self.positions.append(args)
        return 1


class FakeRoot:
    def __init__(self):
        self.callback = None
        self.after_calls = []
        self.cancelled = []
        self.geometries = []

    def winfo_x(self):
        return 20

    def winfo_y(self):
        return 30

    def after(self, delay, callback):
        self.after_calls.append(delay)
        self.callback = callback
        return "drag-job"

    def after_cancel(self, job):
        self.cancelled.append(job)

    def geometry(self, geometry):
        self.geometries.append(geometry)


def _make_window():
    window = object.__new__(ui.DexUI)
    window.root = FakeRoot()
    window._dragging_window = False
    window._drag_after_id = None
    window._draw = Mock()
    return window


def test_header_drag_coalesces_motion_and_uses_latest_position():
    window = _make_window()
    window._on_bg_button_press(SimpleNamespace(y=10, x_root=100, y_root=100))

    window._on_bg_button_move(SimpleNamespace(x_root=110, y_root=120))
    window._on_bg_button_move(SimpleNamespace(x_root=115, y_root=125))

    assert window.root.after_calls == [16]
    window.root.callback()
    assert window.root.geometries == ["+35+55"]


def test_release_applies_final_pending_drag_position():
    window = _make_window()
    window._on_bg_button_press(SimpleNamespace(y=10, x_root=100, y_root=100))
    window._on_bg_button_move(SimpleNamespace(x_root=111, y_root=112))

    window._on_bg_button_release(SimpleNamespace())

    assert window.root.cancelled == ["drag-job"]
    assert window.root.geometries == ["+31+42"]
    assert window._dragging_window is False
    window._draw.assert_called_once_with()


def test_native_drag_uses_cursor_and_window_rect_coordinates():
    window = _make_window()
    window._dragging_window = True
    window._drag_native_api = FakeDragApi(120, 140)
    window._drag_hwnd = 123
    window._drag_offset_x = 20
    window._drag_offset_y = 30
    window._drag_applied_x = 10
    window._drag_applied_y = 20

    ui.DexUI._apply_drag_position(window)

    hwnd, insert_after, x, y, width, height, flags = (
        window._drag_native_api.positions[0]
    )
    assert hwnd.value == 123
    assert insert_after is None
    assert (x, y, width, height, flags) == (
        100, 110, 0, 0, 0x0001 | 0x0004 | 0x0010
    )
    assert window.root.geometries == []


@pytest.mark.skipif(ui.os.name != "nt", reason="Windows drag API")
def test_native_drag_captures_pointer_offset_from_window_frame():
    window = _make_window()
    window.root.tk = object()
    window._windows_drag_api = FakeDragApi(120, 140, (50, 60, 200, 200))
    window._get_windows_frame_handle = Mock(return_value=123)

    ui.DexUI._begin_manual_drag(
        window, SimpleNamespace(x_root=120, y_root=140)
    )

    assert window._windows_drag_api.rect_hwnd == 123
    assert (window._drag_offset_x, window._drag_offset_y) == (70, 80)
    assert (window._orig_x, window._orig_y) == (50, 60)


def test_center_click_does_not_toggle_pause():
    window = _make_window()
    window._on_canvas_click = Mock()
    event = SimpleNamespace(y=ui.HDR_H + 1)

    window._on_bg_button_press(event)

    window._on_canvas_click.assert_not_called()


def test_animation_skips_redraw_while_dragging():
    window = _make_window()
    window._dragging_window = True
    window.root.after = Mock()

    ui.DexUI._animate(window)

    window.root.after.assert_called_once_with(100, window._animate)
    window._draw.assert_not_called()
