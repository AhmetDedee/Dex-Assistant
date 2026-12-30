"""Replace a quoted command in the foreground Windows editor."""

import ctypes
from ctypes import wintypes
import re
import time

import pyautogui
import pyperclip


VK_OEM_COMMA = 0xBC
VK_DECIMAL = 0x6E  # Num Lock on, decimal separator on the numeric keypad
COMMA_KEYS = (VK_OEM_COMMA, VK_DECIMAL)


def parse_command(line):
    match = re.fullmatch(r'[ \t]*(?:"([^"\r\n]+)"|“([^“”\r\n]+)”)[ \t]*', line)
    if match:
        return (match[1] or match[2]).strip() or None
    return None


def check_target(window):
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    deadline = time.monotonic() + 3
    while True:
        if user.GetForegroundWindow() != window:
            raise RuntimeError("Etkin pencere değişti, işlem iptal edildi.")
        # Shift, Ctrl, Alt, Windows and comma must be released before Home.
        if not any(user.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92, *COMMA_KEYS)):
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Kısayol tuşlarını bırakıp tekrar deneyin.")
        time.sleep(0.015)


def navigate(key, *, select=False):
    # Without KEYEVENTF_EXTENDEDKEY Windows treats Home/End as keypad keys
    # and can synthesize a Shift release when Num Lock is active.
    user = ctypes.windll.user32
    vk = {"home": 0x24, "end": 0x23}[key]
    scan = user.MapVirtualKeyW(vk, 0)
    extended, key_up = 1, 2
    if select:
        user.keybd_event(0xA0, 0x2A, 0, 0)
    try:
        user.keybd_event(vk, scan, extended, 0)
        user.keybd_event(vk, scan, extended | key_up, 0)
    finally:
        if select:
            user.keybd_event(0xA0, 0x2A, key_up, 0)


def read_line(window, expected=None, code=None):
    check_target(window)
    saved = pyperclip.paste()
    user = ctypes.windll.user32
    if not saved and user.CountClipboardFormats() and not user.IsClipboardFormatAvailable(13):
        raise RuntimeError("Panoda metin dışı veri var. Önce bir metin kopyalayın.")
    navigate("end")
    navigate("home", select=True)
    time.sleep(0.05)
    temporary = ""
    try:
        check_target(window)
        pyperclip.copy("")
        # Slow editors can miss the first Ctrl+C. Retry the same selection
        # once, without extending the selection or switching windows.
        for _ in range(2):
            check_target(window)
            pyautogui.hotkey("ctrl", "c", _pause=False)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                time.sleep(0.02)
                try:
                    temporary = pyperclip.paste()
                except pyperclip.PyperclipException:
                    continue
                if temporary:
                    break
            if temporary:
                break
        check_target(window)
        if not temporary:
            navigate("end")
            raise RuntimeError("Satır okunamadı. Komutu tek satıra çift tırnakla yazıp imleci sonuna getir.")
        if expected is None or temporary != expected:
            navigate("end")
            if expected is not None:
                raise RuntimeError("Komut satırı değişti, kod eklenmedi.")
            return temporary

        indent = re.match(r'[ \t]*', temporary)[0]
        temporary = indent + code.replace("\n", "\n" + indent)
        pyperclip.copy(temporary)
        check_target(window)
        pyautogui.hotkey("ctrl", "v", _pause=False)
        time.sleep(0.25)
    finally:
        if pyperclip.paste() == temporary:
            pyperclip.copy(saved)


def replace_command(window, generate, log):
    original = read_line(window)
    prompt = parse_command(original)
    if not prompt:
        raise ValueError('Tek satıra çift tırnak içinde bir komut yazın.')
    log("SYS: Komut alındı, kod hazırlanıyor…")
    code = (generate(prompt) or "").strip()
    if not code:
        raise ValueError("Boş kod yanıtı.")
    read_line(window, original, code)
    log("SYS: Kod editöre gönderildi.")
