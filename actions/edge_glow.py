"""A click-through, per-pixel alpha halo on the foreground monitor."""
import ctypes as c
from ctypes import wintypes as w
import math
import time

from PIL import Image

PULSES = 3
PERIOD = 1.6


def opacity(phase):
    return round(255 * math.sin(math.pi * phase) ** 2)


def edge_mask(width, height):
    # Build a low-resolution falloff and upscale once, never per frame.
    scale = max(1, max(width, height) / 440)
    cols, rows = round(width / scale), round(height / scale)
    depth = max(1, min(cols, rows) * .105)
    mask = bytearray(cols * rows)
    for y in range(rows):
        for x in range(cols):
            dx, dy = min(x, cols - 1 - x), min(y, rows - 1 - y)
            if min(dx, dy) > depth * 1.3:
                continue
            wave = 1 + .14 * math.sin(x*.047 + y*.063) + .09 * math.cos(x*.094 - y*.031)
            radius = depth * wave
            a = max(0, 1 - dx / radius) ** 2.6
            b = max(0, 1 - dy / radius) ** 2.6
            mask[y*cols+x] = round(175 * (a + b - .85*a*b))
    return Image.frombytes("L", (cols, rows), bytes(mask)).resize((width, height), Image.Resampling.BICUBIC)


class MonitorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


def show_glow():
    user = c.WinDLL("user32", use_last_error=True)
    gdi = c.WinDLL("gdi32", use_last_error=True)
    handle = w.HANDLE
    ptr = c.c_void_p

    def api(lib, name, result, *args):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, list(args)
        return fn

    foreground = api(user, "GetForegroundWindow", handle)()
    monitor = api(user, "MonitorFromWindow", handle, handle, w.DWORD)(foreground, 1)
    info = MonitorInfo(c.sizeof(MonitorInfo))
    if not api(user, "GetMonitorInfoW", w.BOOL, handle, ptr)(monitor, c.byref(info)):
        raise c.WinError(c.get_last_error())
    r = info.monitor
    width, height = r.right - r.left, r.bottom - r.top
    mask = edge_mask(width, height)
    # UpdateLayeredWindow expects premultiplied BGRA.
    pixels = Image.merge("RGBA", (mask.point(lambda a: a*.19),
                                 mask.point(lambda a: a*.07), mask, mask)).tobytes()
    create = api(user, "CreateWindowExW", handle, w.DWORD, w.LPCWSTR, w.LPCWSTR,
                 w.DWORD, c.c_int, c.c_int, c.c_int, c.c_int, handle, handle, handle, ptr)
    # NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT | TOPMOST
    style = 0x08000000 | 0x80000 | 0x80 | 0x20 | 0x8
    hwnd = create(style, "STATIC", "", 0x80000000, r.left, r.top, width, height,
                  None, None, None, None)
    if not hwnd:
        raise c.WinError(c.get_last_error())
    dc = bitmap = old = None
    select = api(gdi, "SelectObject", handle, handle, handle)
    try:
        dc = api(gdi, "CreateCompatibleDC", handle, handle)(None)
        if not dc:
            raise c.WinError(c.get_last_error())
        # BITMAPINFOHEADER with negative height for a top-down 32-bit DIB.
        header = (c.c_int32 * 10)(40, width, -height, (32 << 16) | 1)
        bits = ptr()
        bitmap = api(gdi, "CreateDIBSection", handle, handle, ptr, w.UINT, ptr, handle, w.DWORD)(
            dc, c.byref(header), 0, c.byref(bits), None, 0)
        if not bitmap or not bits:
            raise c.WinError(c.get_last_error())
        c.memmove(bits, pixels, len(pixels))
        del pixels
        old = select(dc, bitmap)
        if not old:
            raise c.WinError(c.get_last_error())
        update = api(user, "UpdateLayeredWindow", w.BOOL, handle, handle, ptr, ptr,
                     handle, ptr, w.DWORD, ptr, w.DWORD)
        origin, size, source = w.POINT(r.left, r.top), w.SIZE(width, height), w.POINT()
        blend = (c.c_ubyte * 4)(0, 0, 0, 1)
        visible = False
        for _ in range(PULSES):
            start = time.monotonic()
            while True:
                phase = min(1, (time.monotonic() - start) / PERIOD)
                blend[2] = opacity(phase)
                if not update(hwnd, None, c.byref(origin), c.byref(size), dc,
                              c.byref(source), 0, c.byref(blend), 2):
                    raise c.WinError(c.get_last_error())
                if not visible:
                    visible = True
                    # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW
                    show = api(user, "SetWindowPos", w.BOOL, handle, handle,
                               c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
                    if not show(hwnd, -1, 0, 0, 0, 0, 0x53):
                        raise c.WinError(c.get_last_error())
                if phase >= 1:
                    break
                time.sleep(1/35)
    finally:
        api(user, "DestroyWindow", w.BOOL, handle)(hwnd)
        if old:
            select(dc, old)
        if bitmap:
            api(gdi, "DeleteObject", w.BOOL, handle)(bitmap)
        if dc:
            api(gdi, "DeleteDC", w.BOOL, handle)(dc)
