"""
WhatsApp mesaj gönderme — Windows için WhatsApp Desktop URI scheme veya Web.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import time
import unicodedata
import urllib.parse
import webbrowser
from pathlib import Path

import psutil
from app_paths import APP_DIR
from memory.memory_manager import load_memory, update_memory

try:
    import pyperclip
    HAS_PYPERCLIP = True
except ImportError:
    HAS_PYPERCLIP = False

try:
    import pyautogui
    HAS_PYAUTOGUI = True
except ImportError:
    HAS_PYAUTOGUI = False


AUTO_SEND_DELAY_SECONDS = 7.0
BASE_DIR = APP_DIR
PHONEBOOK_FILE = BASE_DIR / "memory" / "phone_book.json"
PREFERRED_BROWSERS = ["chrome", "msedge", "firefox"]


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


def _copy_to_clipboard(text: str) -> None:
    if HAS_PYPERCLIP:
        pyperclip.copy(text)
        return
    # PowerShell fallback
    safe = text.replace("'", "`'")
    subprocess.run(
        ["powershell", "-Command", f"Set-Clipboard -Value '{safe}'"],
        check=True, timeout=5,
    )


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


def _activate_whatsapp_window() -> bool:
    if not HAS_PYAUTOGUI:
        return False
    if not hasattr(pyautogui, "getWindowsWithTitle"):
        return False
    try:
        windows = pyautogui.getWindowsWithTitle("WhatsApp")
        if windows:
            window = windows[0]
            window.activate()
            time.sleep(0.5)
            if all(hasattr(window, attr) for attr in ("left", "top", "width", "height")):
                try:
                    x = window.left + window.width // 2
                    y = window.top + window.height - 80
                    pyautogui.click(x, y)
                    time.sleep(0.2)
                except Exception:
                    pass
            return True
    except Exception:
        pass
    return False


def _get_whatsapp_desktop_window():
    if not HAS_PYAUTOGUI or os.name != "nt":
        return None
    try:
        for window in pyautogui.getWindowsWithTitle("WhatsApp"):
            hwnd = getattr(window, "_hWnd", None)
            if not hwnd:
                continue
            process_id = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
            process_name = psutil.Process(process_id.value).name().casefold()
            if process_name.startswith("whatsapp"):
                return window
    except Exception:
        pass
    return None


def _focus_message_composer(window) -> bool:
    if not all(hasattr(window, attr) for attr in ("left", "top", "width", "height")):
        return False
    try:
        window.activate()
        time.sleep(0.5)
        x = window.left + window.width // 2
        y = window.top + window.height - 80
        pyautogui.click(x, y)
        time.sleep(0.2)
        return True
    except Exception:
        return False


def _search_whatsapp_desktop_contact(
    recipient_name: str,
    message: str,
    send_now: bool,
) -> tuple[bool, str]:
    if not HAS_PYAUTOGUI:
        return False, "Kişi rehberde bulunamadı; WhatsApp araması için pyautogui gerekli."
    if os.name != "nt":
        return False, "Kayıtlı olmayan kişiyi otomatik aramak için WhatsApp Desktop gerekli."

    try:
        window = _get_whatsapp_desktop_window()
        if not window:
            os.startfile("whatsapp://")
            time.sleep(AUTO_SEND_DELAY_SECONDS)
            window = _get_whatsapp_desktop_window()
        if not window:
            return False, "WhatsApp Desktop penceresi bulunamadı; kişi araması yapılamadı."

        window.activate()
        time.sleep(0.5)
        pyautogui.hotkey("ctrl", "n")
        time.sleep(0.8)
        _copy_to_clipboard(recipient_name)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(1.5)
        pyautogui.press("down")
        pyautogui.press("enter")
        time.sleep(1.5)

        if message and message.strip():
            if not _focus_message_composer(window):
                return False, "WhatsApp araması açıldı ancak mesaj alanına odaklanılamadı."
            _copy_to_clipboard(message.strip())
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.2)
            if send_now:
                pyautogui.press("enter")

        action = "gönderildi" if send_now and message.strip() else "sohbete yazıldı"
        return True, f"WhatsApp aramasında '{recipient_name}' için en yakın sonuç {action}."
    except Exception as exc:
        return False, f"WhatsApp kişi araması başarısız: {exc}"


def _auto_send_with_pyautogui(message: str = "") -> tuple[bool, str]:
    if not HAS_PYAUTOGUI:
        return False, "pyautogui kurulu değil — otomatik gönderim yapılamadı."
    try:
        time.sleep(AUTO_SEND_DELAY_SECONDS)
        if not _activate_whatsapp_window():
            return False, "WhatsApp penceresi etkinleştirilemedi; güvenlik için gönderim durduruldu."
        if message and message.strip():
            if HAS_PYPERCLIP:
                pyperclip.copy(message)
                time.sleep(0.3)
                pyautogui.hotkey("ctrl", "v")
            else:
                pyautogui.typewrite(message, interval=0.02)
                time.sleep(0.2)
        pyautogui.press("enter")
        return True, "ok"
    except Exception as exc:
        return False, str(exc)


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
        if resolved_name:
            found, detail = _search_whatsapp_desktop_contact(
                resolved_name,
                message,
                send_now and bool(message and message.strip()),
            )
            return detail
        return "WhatsApp mesajı için kişi adı veya telefon numarası gerekli."

    has_message = bool(message and message.strip())
    draft_only = not send_now or not has_message
    if app_target in {"auto", "desktop"}:
        desktop_message = message if has_message else ""
        ok, detail = _open_whatsapp_desktop_via_scheme(
            normalized_phone,
            desktop_message,
            fill_text=has_message,
        )
        if ok:
            source_note = " (rehberden bulundu)" if contact_source == "phone_book" else ""
            label = resolved_name or f"+{normalized_phone}"
            if draft_only:
                return f"WhatsApp Desktop içinde {label}{source_note} için sohbet açıldı. Mesajınızı yazabilirsiniz."
            ok_send, send_detail = _auto_send_with_pyautogui()
            if ok_send:
                return f"WhatsApp Desktop üzerinden {label}{source_note} kişisine mesaj gönderildi."
            return (
                f"WhatsApp Desktop sohbeti açıldı ama otomatik gönderim yapılamadı: {send_detail}. "
                "Enter'a basarak gönderebilirsin."
            )
        if app_target == "desktop":
            return f"WhatsApp Desktop açılırken hata oldu: {detail}"

    ok, detail = _open_whatsapp_web(normalized_phone, message if not draft_only else "", fill_text=not draft_only)
    if not ok:
        return detail

    source_note = " (rehberden bulundu)" if contact_source == "phone_book" else ""
    label = resolved_name or f"+{normalized_phone}"

    if draft_only:
        return (
            f"WhatsApp Web {label}{source_note} için tarayıcıda açıldı. Mesajınızı yazıp Enter'a basabilirsiniz."
        )

    ok_send, send_detail = _auto_send_with_pyautogui()
    if ok_send:
        return f"WhatsApp Web üzerinden {label}{source_note} kişisine mesaj gönderildi."

    return (
        "WhatsApp Web açıldı ama otomatik gönderim yapılamadı. "
        f"{send_detail}. Enter'a basarak gönderebilirsin."
    )
