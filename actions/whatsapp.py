"""
WhatsApp mesaj taslağı — Windows için WhatsApp Desktop URI scheme veya Web.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import unicodedata
import urllib.parse
import webbrowser
from pathlib import Path

from app_paths import APP_DIR
from memory.memory_manager import load_memory, update_memory

BASE_DIR = APP_DIR
PHONEBOOK_FILE = BASE_DIR / "memory" / "phone_book.json"


def _normalize_phone(phone_number: str) -> str:
    digits = re.sub(r"\D+", "", phone_number or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = "90" + digits[1:]
    elif len(digits) == 10:
        digits = "90" + digits
    if len(digits) < 8 or len(digits) > 15:
        raise ValueError(
            "Telefon numarası uluslararası formatta olmalı. "
            "Örn: +905551112233"
        )
    return digits


def _normalize_lookup(text: str) -> str:
    text = (text or "").strip().casefold()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ı", "i")
    text = text.replace("'", "").replace("’", "")
    text = re.sub(r"\s+", " ", text)
    return text


def _contact_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _normalize_lookup(name)).strip("_") or "contact"


def _load_contacts() -> dict:
    memory = load_memory()
    contacts = memory.get("whatsapp_contacts", {})
    return contacts if isinstance(contacts, dict) else {}


def _load_phone_book() -> dict:
    try:
        if PHONEBOOK_FILE.exists():
            return json.loads(PHONEBOOK_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_phone_book(phone_book: dict):
    PHONEBOOK_FILE.parent.mkdir(parents=True, exist_ok=True)
    PHONEBOOK_FILE.write_text(
        json.dumps(phone_book, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _contact_candidates() -> list[dict]:
    candidates = []
    for source_name, source in (("whatsapp", _load_contacts()), ("phone_book", _load_phone_book())):
        if not isinstance(source, dict):
            continue
        for key, entry in source.items():
            if not isinstance(entry, dict):
                continue
            item = dict(entry)
            item.setdefault("display_name", key)
            item["_source"] = source_name
            item["_key"] = key
            candidates.append(item)
    return candidates


def _match_score(needle: str, candidate: str) -> int:
    candidate_norm = _normalize_lookup(candidate)
    if not candidate_norm:
        return 0
    if candidate_norm == needle:
        return 300
    if candidate_norm.startswith(needle):
        return 220
    if needle.startswith(candidate_norm):
        suffix = needle[len(candidate_norm):]
        if suffix in {
            "e", "a", "ye", "ya", "i", "ı", "u", "ü", "yi", "yı", "yu", "yü",
            "de", "da", "den", "dan", "te", "ta", "ten", "tan", "le", "la",
            "in", "ın", "un", "ün", "nin", "nın", "nun", "nün",
        }:
            return 280 - len(suffix)
        return 160
    if needle in candidate_norm:
        return 160
    needle_parts = needle.split()
    if needle_parts and all(part in candidate_norm for part in needle_parts):
        return 120
    return 0


def _find_contact(recipient_name: str) -> dict | None:
    needle = _normalize_lookup(recipient_name)
    if not needle:
        return None

    best_match = None
    best_score = 0
    for entry in _contact_candidates():
        names = [entry.get("display_name", ""), entry.get("_key", "")]
        aliases = entry.get("aliases", [])
        if isinstance(aliases, list):
            names.extend(str(alias) for alias in aliases)
        elif aliases:
            names.append(str(aliases))

        for name in names:
            score = _match_score(needle, name)
            if score < 270:
                continue
            if score == best_score and best_match != entry:
                best_match = None
            if score > best_score:
                best_score = score
                best_match = entry

    return best_match


def save_whatsapp_contact(display_name: str, phone_number: str, aliases: str = "") -> str:
    if not display_name or not display_name.strip():
        return "Kişi adı boş olamaz."

    try:
        normalized_phone = _normalize_phone(phone_number)
    except ValueError as exc:
        return str(exc)

    alias_list = []
    if aliases and aliases.strip():
        alias_list = [part.strip() for part in aliases.split(",") if part.strip()]

    key = _contact_key(display_name)
    update_memory(
        {
            "whatsapp_contacts": {
                key: {
                    "value": f"+{normalized_phone}",
                    "display_name": display_name.strip(),
                    "aliases": alias_list,
                }
            }
        }
    )

    if alias_list:
        return f"{display_name.strip()} WhatsApp kişilerine kaydedildi. Takma adlar: {', '.join(alias_list)}"
    return f"{display_name.strip()} WhatsApp kişilerine kaydedildi."


def _open_url(url: str) -> None:
    webbrowser.open(url)


def _open_whatsapp_desktop_via_scheme(phone_number: str, message: str, fill_text: bool = True) -> tuple[bool, str]:
    url = f"whatsapp://send?phone={phone_number}"
    if fill_text and message.strip():
        encoded_message = urllib.parse.quote(message.strip())
        url = f"{url}&text={encoded_message}"
    try:
        if os.name == "nt":
            os.startfile(url)
        else:
            webbrowser.open(url)
    except Exception as exc:
        return False, f"WhatsApp Desktop açılamadı: {exc}"
    return True, "WhatsApp Desktop sohbeti açıldı."


def _open_whatsapp_web(phone_number: str, message: str, fill_text: bool = True) -> tuple[bool, str]:
    url = f"https://web.whatsapp.com/send?phone={phone_number}"
    if fill_text and message.strip():
        encoded_message = urllib.parse.quote(message.strip())
        url = f"{url}&text={encoded_message}"
    try:
        _open_url(url)
    except Exception as exc:
        return False, f"WhatsApp Web açılamadı: {exc}"
    return True, "web tarayıcı"


def send_whatsapp_message(
    message: str = "",
    phone_number: str = "",
    recipient_name: str = "",
    send_now: bool = False,
    app_target: str = "auto",
) -> str:
    app_target = (app_target or "auto").strip().lower()
    if app_target not in {"auto", "desktop", "web"}:
        app_target = "auto"

    normalized_phone = ""
    if phone_number and phone_number.strip():
        try:
            normalized_phone = _normalize_phone(phone_number)
        except ValueError as exc:
            return str(exc)

    resolved_name = recipient_name.strip() if recipient_name else ""
    contact = _find_contact(resolved_name) if resolved_name else None

    if contact and not normalized_phone:
        stored_phone = str(contact.get("value", "")).strip()
        try:
            normalized_phone = _normalize_phone(stored_phone)
        except ValueError:
            normalized_phone = ""
        resolved_name = str(contact.get("display_name", resolved_name)).strip() or resolved_name
        contact_source = contact.get("_source", "")
    else:
        contact_source = ""

    if not normalized_phone:
        return "WhatsApp alıcısı doğrulanamadı. Taslak açılmadı ve gönderim yapılmadı."
    if not _internet_available():
        return "İnternet bağlantısı yok. WhatsApp mesajı gönderilmedi."
    # Legacy callers may still supply send_now. Never automate the Send action.
    fill = bool(message and message.strip())
    if app_target in ("auto","desktop"):
        ok, detail = _open_whatsapp_desktop_via_scheme(normalized_phone, message, fill_text=fill)
        if not ok and app_target=="desktop":
            return detail
    else:
        ok = False
    if not ok:
        ok, detail = _open_whatsapp_web(normalized_phone,message,fill_text=fill)
    if not ok:
        return detail
    return "WhatsApp taslağı açıldı. Alıcıyı ve metni kontrol edip Gönder’e bas." if fill else "WhatsApp sohbeti açıldı."


def _internet_available():
    if os.name != "nt":
        return True
    try:
        flags = ctypes.c_ulong()
        return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags),0))
    except (AttributeError, OSError):
        return False
