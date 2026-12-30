# Dex
from __future__ import annotations

import json
import base64
import os
import tempfile

SECRETS = ("gemini_api_key", "youtube_api_key")


def protect(value):
    import win32crypt
    blob = win32crypt.CryptProtectData(value.encode(), "Dex", None, None, None, 1)
    return "dpapi:" + base64.b64encode(blob).decode("ascii")


def reveal(value):
    if not isinstance(value, str) or not value.startswith("dpapi:"):
        return value
    try:
        import win32crypt
        blob = base64.b64decode(value[6:], validate=True)
        return win32crypt.CryptUnprotectData(blob, None, None, None, 1)[1].decode()
    except Exception:
        return ""


from app_paths import APP_DIR


BASE_DIR = APP_DIR
CONFIG_DIR = BASE_DIR / "config"
CONFIG_PATH = CONFIG_DIR / "api_keys.json"


DEFAULT_CONFIG = {
    "gemini_api_key": "",
    "voice": "Charon",
    "local_only": False,
    "youtube_api_key": "",
    "youtube_channel_handle": "",
    "weather_location": "",  # Boş bırakılırsa otomatik algılama yapılır
}


def load_app_config() -> dict:
    config = dict(DEFAULT_CONFIG)
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            config.update(raw)
            for key in SECRETS:
                config[key] = reveal(config[key])
    except Exception:
        pass
    return config


def save_app_config(updates: dict) -> dict:
    config = load_app_config()
    for key, value in (updates or {}).items():
        if value is None:
            continue
        config[key] = value
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    stored = config.copy()
    for key in SECRETS:
        if stored[key]:
            stored[key] = protect(stored[key])
    with tempfile.NamedTemporaryFile(dir=CONFIG_DIR, delete=False, mode="w", encoding="utf8") as f:
        json.dump(stored, f, ensure_ascii=False, indent=2)
    os.replace(f.name, CONFIG_PATH)
    return config


def get_app_config_value(key: str, default=None):
    return load_app_config().get(key, default)


def has_gemini_api_key() -> bool:
    value = str(get_app_config_value("gemini_api_key", "") or "").strip()
    return bool(value)


def clean_gemini_key(value):
    key = str(value or "").strip().strip("\ufeff\u200b").strip()
    if len(key)>1 and key[0] in ("'", '"') and key[-1]==key[0]:
        key = key[1:-1].strip()
    if key and (len(key)<16 or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key)):
        raise ValueError("Gemini anahtarını boşluk olmadan, yalnızca anahtar metni olarak gir.")
    return key
