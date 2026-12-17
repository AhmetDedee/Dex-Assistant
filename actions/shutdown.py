"""
Dex'i kapatma aracı — "Dex Kapan" dediğinde uygulamayı tamamen kapatır
Dex
"""

from __future__ import annotations
import sys
import os
import signal
import time


def shutdown_dex() -> str:
    """
    Dex uygulamasını tamamen kapatır (hem arka plan hem ekran).
    
    Kullanıcı "Dex Kapan" söylediğinde çalışır.
    Uygulamanın tüm process'lerini sonlandırır.
    
    Returns:
        str: Kapatılıyor mesajı
    """
    try:
        # Kapatma yanıtı çalınsın diye kısa bekle
        time.sleep(0.3)

        # Süreç seviyesinde anında çıkış
        os._exit(0)
    except Exception:
        os._exit(0)


