"""
TTS (Text-to-Speech) — Windows için PowerShell SAPI kullanır.
Ek kurulum gerektirmez, Windows built-in sesleri destekler.
"""

import base64
import subprocess
import threading


def speak_text(text: str, on_done=None, blocking: bool = False, on_error=None):
    """
    Metni sesli olarak okur (Windows SAPI).
    on_done: okuma bitince çağrılacak fonksiyon (opsiyonel)
    blocking: True ise bitene kadar bekler
    """
    if not text or not text.strip():
        if on_done:
            on_done()
        return

    max_len = 500
    if len(text) > max_len:
        text = text[:max_len] + "..."

    encoded_text = base64.b64encode(text.encode("utf-8")).decode("ascii")
    script = (
        "Add-Type -AssemblyName System.Speech; "
        f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$text = [System.Text.Encoding]::UTF8.GetString("
        f"[System.Convert]::FromBase64String('{encoded_text}')); "
        "$s.Speak($text)"
    )
    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")

    def _run():
        try:
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-EncodedCommand",
                    encoded_script,
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or "").strip()
            error = RuntimeError(
                f"Windows SAPI exited with code {exc.returncode}"
                + (f": {detail[:300]}" if detail else "")
            )
            if on_error:
                on_error(error)
                return
            raise error from exc
        except Exception as exc:
            if on_error:
                on_error(exc)
                return
            raise
        else:
            if on_done:
                on_done()

    if blocking:
        _run()
    else:
        threading.Thread(target=_run, daemon=True).start()


def get_available_voices() -> list[str]:
    """Windows'taki mevcut SAPI seslerini listeler."""
    try:
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"
        )
        result = subprocess.run(
            ["powershell", "-Command", script],
            capture_output=True, text=True, timeout=10,
        )
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except Exception:
        return []
