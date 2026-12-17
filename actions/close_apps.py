"""Close open desktop applications while keeping Dex and Windows shell alive."""

from __future__ import annotations

import ctypes
import os
import re
import time
from ctypes import wintypes

import psutil


_CLOSE_WORDS = {"kapat", "kapatin", "close", "quit", "terminate"}
_ALL_WORDS = {"tum", "butun", "hepsi", "hepsini", "all", "everything"}
_APP_WORD_RE = re.compile(r"\b(?:uygulama\w*|program\w*)\b")
_SHELL_WINDOW_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
}
_NEVER_TERMINATE = {
    "applicationframehost.exe",
    "dwm.exe",
    "explorer.exe",
    "fontdrvhost.exe",
    "lsass.exe",
    "runtimebroker.exe",
    "searchhost.exe",
    "services.exe",
    "shellexperiencehost.exe",
    "sihost.exe",
    "startmenuexperiencehost.exe",
    "svchost.exe",
    "system",
    "textinputhost.exe",
    "wininit.exe",
    "winlogon.exe",
}


def _normalize_command(text: str) -> str:
    normalized = str(text or "").lower().strip()
    normalized = normalized.replace("/", " ").replace("\\", " ").replace("-", " ")
    return (
        normalized.replace("ç", "c")
        .replace("ğ", "g")
        .replace("ı", "i")
        .replace("ş", "s")
        .replace("ü", "u")
        .replace("ö", "o")
    )


def _tokenize_command(text: str) -> list[str]:
    return re.findall(r"[a-z]+", _normalize_command(text))


def is_close_all_apps_command(text: str) -> bool:
    normalized = _normalize_command(text)
    words = set(_tokenize_command(text))
    wants_close = bool(words & _CLOSE_WORDS)
    wants_all = bool(words & _ALL_WORDS) or "her seyi" in normalized
    refers_to_apps = bool(_APP_WORD_RE.search(normalized))
    return wants_close and wants_all and refers_to_apps


def is_close_all_apps_command_prefix(text: str) -> bool:
    normalized = _normalize_command(text)
    tokens = _tokenize_command(text)
    if not tokens:
        return False

    has_all = any(token in _ALL_WORDS for token in tokens)
    has_app = any(
        token.startswith("uygulama") or token.startswith("program") or token in {"pencere", "pencereler"}
        for token in tokens
    )
    if has_all and has_app:
        return True

    prefixes = (
        "dex tum uygulama",
        "dex butun uygulama",
        "dex tum program",
        "dex butun program",
        "dex tum",
        "dex butun",
        "tum uygulama",
        "butun uygulama",
        "tum program",
        "butun program",
        "her seyi kapat",
    )
    return bool(normalized) and any(prefix.startswith(normalized) or normalized.startswith(prefix) for prefix in prefixes)


def close_all_apps_except_dex(grace_seconds: float = 0.8) -> str:
    """Close visible top-level app windows; force-close remaining non-system apps."""
    if os.name != "nt":
        return "Açık uygulamaları topluca kapatma yalnızca Windows'ta destekleniyor."

    user32 = ctypes.windll.user32
    enum_windows_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.EnumWindows.argtypes = [enum_windows_proc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    own_pid = os.getpid()
    windows: list[tuple[int, int, str]] = []

    @enum_windows_proc
    def collect(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True

        class_buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buffer, len(class_buffer))
        if class_buffer.value in _SHELL_WINDOW_CLASSES:
            return True

        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        pid = int(process_id.value)
        if not pid or pid == own_pid:
            return True

        try:
            process_name = psutil.Process(pid).name().lower()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return True

        windows.append((int(hwnd), pid, process_name))
        return True

    user32.EnumWindows(collect, 0)
    if not windows:
        return "Dex dışında kapatılacak açık uygulama penceresi bulunamadı."

    close_message = 0x0010  # WM_CLOSE
    for hwnd, _pid, _name in windows:
        user32.PostMessageW(hwnd, close_message, 0, 0)

    time.sleep(max(0.0, grace_seconds))
    remaining = [
        (hwnd, pid, name)
        for hwnd, pid, name in windows
        if user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd)
    ]

    terminated: set[int] = set()
    for _hwnd, pid, process_name in remaining:
        if process_name in _NEVER_TERMINATE or pid in terminated:
            continue
        try:
            psutil.Process(pid).terminate()
            terminated.add(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if terminated:
        processes = []
        for pid in terminated:
            try:
                processes.append(psutil.Process(pid))
            except psutil.NoSuchProcess:
                pass
        _gone, alive = psutil.wait_procs(processes, timeout=0.25)
        for process in alive:
            try:
                process.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    return (
        f"Kapatma isteği {len(windows)} pencereye gönderildi; "
        f"yanıt vermeyen {len(terminated)} uygulama zorla kapatıldı. "
        "Kaydedilmemiş değişiklikler kaybolmuş olabilir."
    )