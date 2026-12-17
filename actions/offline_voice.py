"""Offline Turkish speech recognition for fixed local commands."""

from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from pathlib import Path
from typing import Callable

import pyaudio


SAMPLE_RATE = 16000
CHUNK_SIZE = 4000


def _short_windows_path(path: str) -> str:
    buffer = ctypes.create_unicode_buffer(32768)
    get_short_path_name = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    get_short_path_name.argtypes = (
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
    )
    get_short_path_name.restype = ctypes.c_uint32
    length = get_short_path_name(path, buffer, len(buffer))
    if length == 0:
        raise ctypes.WinError(ctypes.get_last_error())
    if length >= len(buffer):
        raise OSError("Windows short path exceeds the supported path length.")
    return buffer.value


def get_vosk_compatible_model_path(model_path: Path) -> str:
    resolved_path = str(Path(model_path).resolve())
    if os.name != "nt" or resolved_path.isascii():
        return resolved_path

    try:
        short_path = _short_windows_path(resolved_path)
    except OSError as exc:
        raise OSError(
            "Vosk cannot read this non-ASCII path and Windows could not provide "
            "an ASCII short path."
        ) from exc

    if not short_path.isascii():
        raise OSError(
            "Vosk cannot read this non-ASCII path; enable Windows 8.3 short names "
            "or move Dex to an ASCII-only path."
        )
    return short_path


def is_vosk_model_installed(model_path: Path) -> bool:
    model_path = Path(model_path)
    return (
        (model_path / "final.mdl").is_file()
        or (model_path / "am" / "final.mdl").is_file()
    )


class OfflineVoiceListener:
    def __init__(
        self,
        model_path: Path,
        on_command: Callable[[str], None],
        on_status: Callable[[str], None],
    ):
        self.model_path = Path(model_path)
        self.on_command = on_command
        self.on_status = on_status
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._model = None
        self._failed = False
        self._retry_after = 0.0

    def start(self) -> None:
        if (
            self._failed
            or time.monotonic() < self._retry_after
            or (self._thread and self._thread.is_alive())
        ):
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._listen,
            daemon=True,
            name="DexOfflineVoice",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=5.0)

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _listen(self) -> None:
        audio = None
        stream = None
        try:
            if not is_vosk_model_installed(self.model_path):
                raise FileNotFoundError(
                    f"Türkçe çevrim dışı ses modeli bulunamadı: {self.model_path}. "
                    "Modeli kurmak için setup.bat dosyasını yeniden çalıştırın."
                )

            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)
            if self._model is None:
                try:
                    self._model = Model(
                        get_vosk_compatible_model_path(self.model_path)
                    )
                except Exception as exc:
                    self._failed = True
                    self.on_status(
                        f"ERR: Çevrim dışı ses modeli yüklenemedi: {exc}"
                    )
                    return

            if self._stop_event.is_set():
                return

            audio = pyaudio.PyAudio()
            stream = audio.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=SAMPLE_RATE,
                input=True,
                frames_per_buffer=CHUNK_SIZE,
            )
            recognizer = KaldiRecognizer(self._model, SAMPLE_RATE)
            self.on_status("Çevrim dışı sesli komutlar hazır.")

            while not self._stop_event.is_set():
                data = stream.read(CHUNK_SIZE, exception_on_overflow=False)
                if recognizer.AcceptWaveform(data):
                    transcript = str(json.loads(recognizer.Result()).get("text", "")).strip()
                    if transcript:
                        self.on_command(transcript)
        except (FileNotFoundError, ImportError) as exc:
            self._failed = True
            self.on_status(f"ERR: Çevrim dışı ses tanıma başlatılamadı: {exc}")
        except Exception as exc:
            self._retry_after = time.monotonic() + 10.0
            self.on_status(
                f"ERR: Çevrim dışı mikrofon açılamadı; 10 saniye sonra yeniden denenecek: {exc}"
            )
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except OSError as exc:
                    self.on_status(f"ERR: Mikrofon kapatılamadı: {exc}")
            if audio is not None:
                audio.terminate()
