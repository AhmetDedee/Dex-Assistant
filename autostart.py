"""Windows per-user startup registration for Dex."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

try:
    import winreg
except ImportError:
    winreg = None


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Dex"


def get_startup_command() -> str:
    if getattr(sys, "frozen", False):
        command = [sys.executable]
    else:
        python_executable = Path(sys.executable)
        pythonw_executable = python_executable.with_name("pythonw.exe")
        executable = (
            str(pythonw_executable)
            if pythonw_executable.exists()
            else sys.executable
        )
        command = [executable, str(Path(__file__).resolve().with_name("main.py"))]
    return subprocess.list2cmdline(command)


def set_windows_startup(enabled: bool) -> None:
    if winreg is None:
        raise OSError("Windows başlangıç kaydı yalnızca Windows'ta kullanılabilir.")

    if enabled:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(
                key,
                VALUE_NAME,
                0,
                winreg.REG_SZ,
                get_startup_command(),
            )
        return

    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY,
            0,
            winreg.KEY_SET_VALUE,
        )
    except FileNotFoundError:
        return

    with key:
        try:
            winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass
