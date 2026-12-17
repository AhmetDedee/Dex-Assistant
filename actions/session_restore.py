"""
Session restore — Windows için açık uygulama ve tarayıcı oturumu kaydetme/geri yükleme.
"""

import ctypes
import datetime
import json
import os
import shutil
import subprocess
import sys
import webbrowser
from ctypes import wintypes
from pathlib import Path

import psutil
from actions.open_app import APP_ALIASES, open_app
from app_paths import APP_DIR

BASE_DIR = APP_DIR
SESSION_STATE_PATH = BASE_DIR / "config" / "session_restore.json"

BROWSER_EXES = {
    "chrome.exe": "chrome",
    "msedge.exe": "msedge",
    "firefox.exe": "firefox",
}

BROWSER_RESTORE_FLAGS = {
    "chrome.exe": ["--restore-last-session"],
    "msedge.exe": ["--restore-last-session"],
    "firefox.exe": ["-restore"],
}

SYSTEM_EXE_FILTER = {
    "applicationframehost.exe",
    "shellexperiencehost.exe",
    "searchui.exe",
    "dllhost.exe",
    "taskmgr.exe",
    "runtimebroker.exe",
    "systemsettings.exe",
    "explorer.exe",
}

USER32 = ctypes.WinDLL("user32", use_last_error=True)
ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _enum_visible_windows() -> list[dict]:
    windows: list[dict] = []

    def _callback(hwnd, lparam):
        if not USER32.IsWindowVisible(hwnd):
            return True
        length = USER32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        USER32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title == "Program Manager":
            return True

        pid = wintypes.DWORD()
        USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            proc = psutil.Process(pid.value)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return True

        exe_name = proc.name().lower()
        if exe_name in SYSTEM_EXE_FILTER:
            return True
        if exe_name in {Path(sys.executable).name.lower(), "python.exe", "pythonw.exe"}:
            return True

        windows.append({
            "pid": pid.value,
            "exe": exe_name,
            "path": proc.exe() if proc and proc.is_running() else None,
            "title": title,
            "cmdline": proc.cmdline() if proc and proc.is_running() else [],
        })
        return True

    USER32.EnumWindows(ENUM_WINDOWS_PROC(_callback), 0)
    return windows


def _normalize_app_name(exe_name: str) -> str | None:
    if not exe_name:
        return None
    normalized = exe_name.lower().strip()
    if normalized.endswith(".exe"):
        normalized = normalized[:-4]
    if normalized in APP_ALIASES:
        return normalized
    if normalized in {"edge", "chrome", "firefox", "spotify", "notepad", "code", "discord", "slack", "telegram", "zoom"}:
        return normalized
    return None


def _ensure_session_dir() -> None:
    SESSION_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)


def save_current_session_state() -> dict:
    windows = _enum_visible_windows()
    state = {
        "saved_at": datetime.datetime.now().isoformat(),
        "windows": windows,
    }
    _ensure_session_dir()
    SESSION_STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return state


def load_saved_session_state() -> dict | None:
    try:
        if not SESSION_STATE_PATH.exists():
            return None
        raw = json.loads(SESSION_STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
    except Exception:
        pass
    return None


def delete_saved_session_state() -> None:
    try:
        if SESSION_STATE_PATH.exists():
            SESSION_STATE_PATH.unlink()
    except Exception:
        pass


def has_saved_session() -> bool:
    return SESSION_STATE_PATH.exists()


def _open_with_restore(exe_name: str) -> str:
    exe_name = exe_name.lower()
    if exe_name not in BROWSER_EXES:
        return f"Tarayıcı geri yüklemesi desteklenmiyor: {exe_name}"

    browser_cmd = BROWSER_EXES[exe_name]
    args = [browser_cmd] + BROWSER_RESTORE_FLAGS.get(exe_name, [])
    path = shutil.which(browser_cmd)
    if path:
        try:
            subprocess.Popen(args, shell=False)
            return f"{browser_cmd} başlatıldı ve son oturum geri yüklenmeye çalışıldı."
        except Exception as exc:
            return f"{browser_cmd} açılamadı: {exc}"

    return open_app(browser_cmd)


def _open_app_by_exe(exe_name: str, exe_path: str | None = None) -> str:
    if not exe_name:
        return "Uygulama adı yok."
    exe_name = exe_name.lower()
    if exe_name in BROWSER_EXES:
        return _open_with_restore(exe_name)

    if exe_path and Path(exe_path).exists():
        try:
            subprocess.Popen([exe_path], shell=False)
            return f"{exe_name} açıldı."
        except Exception:
            pass

    normalized = _normalize_app_name(exe_name)
    if normalized:
        return open_app(normalized)

    return f"{exe_name} için otomatik açma desteklenmiyor."


def restore_saved_session_state() -> str:
    state = load_saved_session_state()
    if not state or "windows" not in state:
        return "Kayıtlı oturum bulunamadı."

    windows = state.get("windows", [])
    if not windows:
        return "Kayıtlı oturum boş."

    results = []
    seen = set()
    browser_restored = set()

    for window in windows:
        exe_name = str(window.get("exe", "")).lower()
        exe_path = window.get("path")
        app_key = exe_name
        if exe_name in browser_restored and exe_name in BROWSER_EXES:
            continue
        if app_key in seen:
            continue
        seen.add(app_key)

        if exe_name in BROWSER_EXES:
            browser_restored.add(exe_name)
            results.append(_open_with_restore(exe_name))
            continue

        result = _open_app_by_exe(exe_name, exe_path)
        results.append(result)

    if not results:
        return "Kayıtlı oturumdaki uygulamalar açılamadı."

    return "\n".join(results)


def get_session_summary() -> str:
    state = load_saved_session_state()
    if not state:
        return "Kayıtlı oturum yok."
    windows = state.get("windows", [])
    apps = {win["exe"] for win in windows if win.get("exe")}
    browser_apps = [exe for exe in apps if exe in BROWSER_EXES]
    app_count = len(apps)
    raw = state.get("saved_at") or state.get("saved_at_iso")
    try:
        stamp = datetime.datetime.fromisoformat(raw).strftime("%d.%m.%Y  ·  %H:%M")
    except (TypeError, ValueError):
        stamp = "Tarih bilinmiyor"
    summary = f"{stamp}  ·  {app_count} uygulama"
    if browser_apps:
        summary += f"  ·  {len(browser_apps)} tarayıcı"
    return summary

