"""Close open desktop applications and then shut down Windows."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from actions.close_apps import close_all_apps_except_dex


def _normalize_command(text: str) -> str:
    normalized = str(text or "").lower()
    normalized = (
        normalized.replace("ç", "c")
        .replace("ğ", "g")
        .replace("ı", "i")
        .replace("ş", "s")
        .replace("ü", "u")
        .replace("ö", "o")
    )
    return " ".join(re.findall(r"[a-z]+", normalized))


def is_shutdown_computer_command(text: str) -> bool:
    tokens = _normalize_command(text).split()
    refers_to_computer = any(
        token.startswith("bilgisayar") or token == "pc" for token in tokens
    )
    requests_shutdown = any(
        token.startswith(("kapat", "kapan", "shutdown", "shut")) for token in tokens
    )
    return refers_to_computer and requests_shutdown


def is_shutdown_computer_command_prefix(text: str) -> bool:
    tokens = _normalize_command(text).split()
    return any(token.startswith("bilgisayar") or token == "pc" for token in tokens)


def shutdown_computer() -> str:
    """Force-close open user apps while preserving Dex, then start Windows shutdown."""
    if os.name != "nt":
        raise RuntimeError("Bilgisayarı kapatma yalnızca Windows'ta destekleniyor.")

    windows_directory = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
    if not windows_directory:
        raise RuntimeError("Windows sistem klasörü bulunamadı; bilgisayar kapatma başlatılamadı.")

    shutdown_exe = Path(windows_directory) / "System32" / "shutdown.exe"
    if not shutdown_exe.is_file():
        raise RuntimeError(f"Windows kapatma aracı bulunamadı: {shutdown_exe}")

    close_result = close_all_apps_except_dex(grace_seconds=0)
    result = subprocess.run(
        [str(shutdown_exe), "/s", "/f", "/t", "0"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        message = f"Windows kapatma komutu başarısız oldu (kod {result.returncode})"
        if details:
            message += f": {details}"
        raise RuntimeError(message)

    return f"{close_result} Bilgisayar kapatılıyor."
