"""
Çift alkış tetikleyici.
2 saniye içinde 2 alkış → on_wake() çağırır.
"""

import math
import struct
import time
from typing import Callable

CLAP_THRESHOLD = 1800       # Int16 RMS eşiği
CLAP_MIN_GAP   = 0.12       # Aynı alkışın çerçevelere yayılmasını önler
CLAP_WINDOW    = 2.0        # İki alkış bu kadar saniye içinde olmalı


def _rms(data: bytes) -> float:
    count = len(data) // 2
    if count == 0:
        return 0.0
    shorts = struct.unpack(f"{count}h", data)
    return math.sqrt(sum(s * s for s in shorts) / count)


class WakeGestureListener:
    def __init__(self, on_wake: Callable[[], None]):
        self._on_wake = on_wake
        self._running = False
        self._clap_times: list[float] = []

    def start(self):
        self._running = True
        self._clap_times.clear()

    def stop(self):
        self._running = False
        self._clap_times.clear()

    def process_audio(self, data: bytes):
        if not self._running:
            return

        now = time.monotonic()
        self._clap_times = [
            timestamp for timestamp in self._clap_times
            if now - timestamp < CLAP_WINDOW
        ]
        if _rms(data) <= CLAP_THRESHOLD:
            return

        if not self._clap_times or (now - self._clap_times[-1]) > CLAP_MIN_GAP:
            self._clap_times.append(now)
            print(f"[Wake] 👏 Alkış #{len(self._clap_times)}")

            if len(self._clap_times) >= 2:
                self._clap_times.clear()
                print("[Wake] ✅ Çift alkış — ekrana geçiliyor")
                self._on_wake()
