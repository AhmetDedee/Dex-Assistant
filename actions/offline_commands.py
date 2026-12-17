"""Strict command patterns that can be handled without a language model."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from actions.open_app import APP_ALIASES


@dataclass(frozen=True)
class OfflineCommand:
    name: str
    argument: str = ""


def _normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(text or "").lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = normalized.replace("ı", "i")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    return " ".join(normalized.split())


_NORMALIZED_ALIASES = {
    _normalize(alias): alias
    for alias in APP_ALIASES
}


_SYSTEM_QUERIES = {
    "pil": ("pil", "pil durumu", "pil yuzdesi", "batarya"),
    "cpu": ("cpu", "islemci", "islemci durumu"),
    "ram": ("ram", "bellek", "ram durumu"),
    "disk": ("disk", "disk durumu", "depolama"),
    "time": ("saat", "saat kac", "simdi saat kac"),
    "date": ("tarih", "bugun tarih ne", "bugunun tarihi"),
    "network": ("ag", "wifi", "internet durumu", "ag durumu"),
    "all": ("sistem bilgisi", "sistem durumu", "bilgisayar bilgisi"),
}

_FIXED_PHRASES = {
    phrase
    for phrases in _SYSTEM_QUERIES.values()
    for phrase in phrases
} | {
    "hava durumu",
    "hava nasil",
    "hava bugun nasil",
    "bugun hava nasil",
}
_WHATSAPP_ACTIONS = {
    "yaz",
    "mesaj",
    "gonder",
    "yolla",
    "ilet",
    "hazirla",
}


def _match_app_command(text: str) -> str | None:
    command = text
    if command.startswith("dex "):
        command = command[4:].strip()

    if not command.endswith(" ac"):
        return None

    app_text = command[:-3].strip()
    for prefix in ("uygulamayi ", "uygulama ", "programi ", "program "):
        if app_text.startswith(prefix):
            app_text = app_text[len(prefix):].strip()
            break
    if app_text in _NORMALIZED_ALIASES:
        return _NORMALIZED_ALIASES[app_text]

    spaced_suffix = re.fullmatch(r"(.+)\s+(u|yu|yi)", app_text)
    if spaced_suffix and spaced_suffix.group(1) in _NORMALIZED_ALIASES:
        return _NORMALIZED_ALIASES[spaced_suffix.group(1)]

    for suffix in ("yi", "yu", "ni", "nu", "i", "u"):
        stem = app_text[:-len(suffix)] if app_text.endswith(suffix) else ""
        if stem in _NORMALIZED_ALIASES:
            return _NORMALIZED_ALIASES[stem]
    return None


def match_offline_command(text: str) -> OfflineCommand | None:
    """Return a known local command; never infer or execute arbitrary shell text."""
    normalized = _normalize(text)
    if not normalized:
        return None

    words = set(normalized.split())
    if "whatsap" in normalized and words & _WHATSAPP_ACTIONS:
        return OfflineCommand("internet_required", "WhatsApp mesajı")

    app_name = _match_app_command(normalized)
    if app_name:
        return OfflineCommand("open_app", app_name)

    for query, phrases in _SYSTEM_QUERIES.items():
        if normalized in phrases:
            return OfflineCommand("sys_info", query)

    if normalized in {
        "hava durumu",
        "hava nasil",
        "hava bugun nasil",
        "bugun hava nasil",
    }:
        return OfflineCommand("get_weather")

    location_match = re.fullmatch(r"(.+?) icin hava durumu", normalized)
    if location_match:
        location = location_match.group(1).strip()
        if location and location not in {"bugun", "yarin"}:
            return OfflineCommand("get_weather", location)

    return None


def is_offline_command_prefix(text: str) -> bool:
    normalized = _normalize(text)
    if not normalized:
        return False
    if normalized.startswith("dex "):
        normalized = normalized[4:].strip()

    if any(phrase.startswith(normalized) for phrase in _FIXED_PHRASES):
        return True

    app_prefixes = set()
    for alias in APP_ALIASES:
        name = _normalize(alias)
        for ending in (" ac", " u ac", " yu ac", " yi ac", " ni ac"):
            app_prefixes.add(name + ending)
            app_prefixes.add("uygulamayi " + name + ending)
            app_prefixes.add("uygulama " + name + ending)
    return any(phrase.startswith(normalized) for phrase in app_prefixes)
