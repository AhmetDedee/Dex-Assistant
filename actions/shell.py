"""
Terminal komutu çalıştırma — Windows cmd/PowerShell
"""

import subprocess


BLOCKED = [
    "format c:",
    "format d:",
    "del /f /s /q c:\\",
    "rmdir /s /q c:\\",
    "rd /s /q c:\\",
    "shutdown",
    "net user administrator",
    "reg delete hklm",
    "bcdedit",
    "diskpart",
]


def shell_run(command: str, timeout: int = 30) -> str:
    if not command:
        return "Komut belirtilmedi."

    cmd_lower = command.lower().strip()

    for blocked in BLOCKED:
        if blocked in cmd_lower:
            return f"Güvenlik: Bu komut engellendi → {blocked}"

    import ctypes
    if any(c in command for c in "\r\n\0") or len(command) > 500:
        return "Yalnızca kısa, tek satırlık komutlar kabul edilir."
    if ctypes.windll.user32.MessageBoxW(
        None, "Komut bilgisayarında çalışacak ve çıktısı asistana gönderilecek.\n\n" + command,
        "Dex • Terminal komutuna izin veriyor musun?", 0x104 | 0x30
    ) != 6:
        return "Komut kullanıcı tarafından iptal edildi."
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        output = (result.stdout + result.stderr).strip()
        if not output:
            return "Komut başarıyla çalıştı (çıktı yok)."
        if len(output) > 800:
            output = output[:800] + "\n... (çıktı kısaltıldı)"
        return output
    except subprocess.TimeoutExpired:
        return f"Komut zaman aşımına uğradı ({timeout}s)."
    except Exception as e:
        return f"Hata: {e}"
