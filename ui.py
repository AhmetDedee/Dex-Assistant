"""
Dex — UI v3
Concentric teal rings · Segmented arcs
Dex
"""

import ctypes
from ctypes import wintypes
import os, time, math, threading
import queue
import re
import subprocess
import tkinter as tk
import unicodedata
from collections import deque
from pathlib import Path
import psutil
from PIL import Image, ImageTk
from pynput import keyboard

try:
    import pyautogui
except ImportError:
    pyautogui = None

from actions.screen_vision import ScreenAnswer, active_bounds, capture_question
from actions.inline_writer import COMMA_KEYS, replace_command

try:
    import pytesseract
    for base in ("ProgramFiles", "LOCALAPPDATA"):
        ocr = Path(os.environ.get(base, "")) / "Tesseract-OCR" / "tesseract.exe"
        if ocr.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(ocr)
            break
except ImportError:
    pytesseract = None

from actions.shutdown import is_dex_shutdown
from app_config import load_app_config, save_app_config
from app_paths import APP_DIR
from actions.weather import weather_card
from actions.location import current_place
from datetime import datetime
from actions.prayer_times import MONTHS, NAMES, get_prayer_times, prayer_progress
from actions.session_restore import (
    get_session_summary,
    restore_saved_session_state,
    save_current_session_state,
)

BASE_DIR = APP_DIR

SYSTEM_NAME = "D.E.X"
INLINE_WRITE_HOTKEY_ID = 0xD3
WM_HOTKEY = 0x0312
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000

# ── Renk paleti ──────────────────────────────────────────────────────────────
C_BG      = "#020c0c"
C_PRI     = "#00d4c0"
C_ORG     = "#ff6600"
C_ORG2    = "#ff9900"
C_MID     = "#006a62"
C_DIM     = "#0a2a28"
C_DIMMER  = "#061414"
C_TEXT    = "#7dfff6"
C_PANEL   = "#030f0f"
C_GREEN   = "#00ff88"
C_RED     = "#ff3344"
C_MUTED   = "#cc2255"
C_BLUE    = "#4488ff"
C_GOLD    = "#ffcc00"

# Orb durum renkleri
ORB_COLORS = {
    "LISTENING":    (0, 255, 136),
    "SPEAKING":     (68, 136, 255),
    "THINKING":     (255, 204, 0),
    "MUTED":        (200, 30, 80),
    "PAUSED":       (30, 60, 55),
    "ERROR":        (255, 51, 68),
    "INITIALISING": (255, 51, 68),
    "ANALYZING":    (200, 100, 255),  # MOR - Ekran analiz ediliyor
}

# ── Boyutlar ─────────────────────────────────────────────────────────────────
W_TARGET = 2200
H_TARGET = 1320
LEFT_W_T = 360
RIGHT_W_T = 410
HDR_H    = 72
FOOTER_H = 26
INPUT_H  = 34
INPUT_SHORTCUT_WINDOW_MS = 250
CONTROL_H = 146

VOICES = ["Charon", "Puck", "Aoede", "Kore", "Fenrir", "Leda", "Orus", "Zephyr"]

# ── Font sistemi ─────────────────────────────────────────────────────────────
# Grift fontu kullanıcının sisteminde yüklü. Basliklarda daha sert bir vurgu
# icin ayri extra bold aile adini kullaniyoruz.
FONT_BODY_FAMILY = "Grift"
FONT_DISPLAY_FAMILY = "Grift Extra Bold"


def font_body(size: int):
    return (FONT_BODY_FAMILY, size)


def font_body_bold(size: int):
    return (FONT_BODY_FAMILY, size, "bold")


def font_display(size: int):
    return (FONT_DISPLAY_FAMILY, size)


STATE_HEX_COLORS = {
    "LISTENING": C_GREEN,
    "SPEAKING": C_BLUE,
    "THINKING": C_GOLD,
    "INITIALISING": C_RED,
    "ERROR": C_RED,
}


def _normalize_answer_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.lower().replace("ı", "i").replace("ğ", "g").replace("ş", "s").replace("ü", "u").replace("ö", "o").replace("ç", "c")
    text = re.sub(r"[^a-z0-9+/()\-=%\s]", " ", text)
    return " ".join(text.split())


def _extract_answer_targets(answer: str):
    """Return likely answer tokens such as the option letter and numeric value."""
    text = _normalize_answer_text(answer)
    if not text:
        return []

    targets: list[str] = []
    for token in re.findall(r"\b[a-e]\b|\b[0-9]+(?:[.,/][0-9]+)?\b", text):
        targets.append(token)

    if not targets:
        for token in re.findall(r"\b[a-z0-9]+\b", text):
            if len(token) <= 3:
                targets.append(token)

    deduped: list[str] = []
    for token in targets:
        if token not in deduped:
            deduped.append(token)
    return deduped


def _match_target_score(candidate: str, target: str) -> int:
    cand = _normalize_answer_text(candidate)
    tgt = _normalize_answer_text(target)
    if not cand or not tgt:
        return 0
    if cand == tgt:
        return 100
    if cand.replace(" ", "") == tgt.replace(" ", ""):
        return 90
    return 0


def _extract_cursor_target(answer: str):
    text = re.sub(r"[*\x60]", "", str(answer or ""))
    match = re.search(r"(?i)\bCURSOR_TARGET\s*:\s*([^\r\n`*]+)", text)
    if match:
        target = match.group(1).strip()
        return None if not target or target.upper() == "NONE" else target

    text = re.sub(r"[*_`]", "", text)
    match = re.search(
        r"(?im)^\s*(?:net\s+cevap|doğru\s+cevap|cevap)\s*:\s*([a-e]\s*[).]\s*.+?)\s*$",
        text,
    )
    return match.group(1).strip() if match else None


def _cursor_match_tokens(value: str):
    text = str(value or "")
    text = text.replace("−", "-").replace("–", "-")
    text = re.sub(
        r"\\(?:d?frac)\s*\{\s*([^{}]+?)\s*\}\s*\{\s*([^{}]+?)\s*\}",
        r"\1/\2",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\\(?:left|right|displaystyle|mathrm|text)\b", " ", text)
    text = re.sub(r"(?<=\d)[,.](?=\d)", "decimalpoint", text)
    text = _normalize_answer_text(text).replace("decimalpoint", ".")
    tokens = re.findall(r"[a-z]+|[0-9]+(?:[.,][0-9]+)?|[+\-/]", text)

    merged = []
    index = 0
    while index < len(tokens):
        if (
            index + 2 < len(tokens)
            and re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", tokens[index])
            and tokens[index + 1] == "/"
            and re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", tokens[index + 2])
        ):
            merged.append(f"{tokens[index]}/{tokens[index + 2]}")
            index += 3
        else:
            merged.append(tokens[index])
            index += 1
    return merged


def _remove_cursor_target_line(answer: str) -> str:
    return re.sub(r"(?im)^[ \t*\x60]*CURSOR_(?:TARGET|POINT)\s*[:*\x60]+[^\n]*(?:\n|$)", "", str(answer or "")).rstrip()


def _find_ocr_target_bbox(data, target: str, origin_x: int = 0, origin_y: int = 0, estimate=None):
    target_tokens = _cursor_match_tokens(target)
    if not target_tokens:
        return None

    texts = data.get("text", [])
    rows = []
    for index, text in enumerate(texts):
        tokens = _cursor_match_tokens(text)
        if not tokens:
            continue
        y = data["top"][index]
        height = data["height"][index]
        rows.append((y + height / 2, data["left"][index], height, tokens, index))

    rows.sort(key=lambda item: (item[0], item[1]))
    grouped = []
    for row in rows:
        if not grouped or row[0] - grouped[-1]["center_y"] > max(6, row[2] * 0.55):
            grouped.append({"center_y": row[0], "height": row[2], "words": [row]})
            continue
        current = grouped[-1]
        current["words"].append(row)
        current["center_y"] = sum(word[0] for word in current["words"]) / len(current["words"])
        current["height"] = max(current["height"], row[2])

    option_target = len(target_tokens) >= 2 and target_tokens[0] in {"a", "b", "c", "d", "e"}
    matches = []
    for row in grouped:
        row["words"].sort(key=lambda word: word[1])
        flat = [(token, index) for _, _, _, tokens, index in row["words"] for token in tokens]
        for start in range(len(flat) - len(target_tokens) + 1):
            if [item[0] for item in flat[start:start + len(target_tokens)]] != target_tokens:
                continue

            matched = flat[start + (1 if option_target else 0):start + len(target_tokens)]
            indices = [index for _, index in matched]
            if not indices:
                indices = [flat[start][1]]
            left = min(data["left"][index] for index in indices)
            top = min(data["top"][index] for index in indices)
            right = max(data["left"][index] + data["width"][index] for index in indices)
            bottom = max(data["top"][index] + data["height"][index] for index in indices)
            words = list(dict.fromkeys(i for _, i in flat[start:start + len(target_tokens)]))
            if any(data["left"][j] - data["left"][i] - data["width"][i] >
                   max(48, 4 * row["height"]) for i, j in zip(words, words[1:])):
                continue
            end = start + len(target_tokens)
            if end < len(flat) and flat[end][0] in ("+", "-", "/"):
                continue
            if start and not option_target and flat[start-1][0] in ("-", "/"):
                continue
            matches.append((origin_x + (left + right) / 2, origin_y + (top + bottom) / 2))
    if len(matches) == 1:
        return matches[0]
    if matches and estimate:
        nearby = sorted((math.dist(pt, estimate), pt) for pt in matches)
        if nearby[0][0] <= 55 and nearby[1][0] - nearby[0][0] >= 35:
            return nearby[0][1]
    return None


def _answer_region_unchanged(before, after, point, bounds):
    from PIL import ImageChops
    if before.size != after.size:
        return False
    x, y = (round((v-o)*size/span) for v,o,size,span in zip(point,bounds,before.size,bounds[2:]))
    if not (0 <= x < before.width and 0 <= y < before.height):
        return False
    box = (max(0,x-75), max(0,y-24), min(before.width,x+76), min(before.height,y+25))
    diff = ImageChops.difference(before.crop(box), after.crop(box)).convert("L")
    return sum(diff.histogram()[35:]) <= 10


def _resolve_log_cursor_target(bbox, root_x: int, root_y: int, widget_w: int = 0, widget_h: int = 0):
    """Return the safest screen coordinates for the end of the chat log."""
    if bbox:
        x, y, width, height = bbox
        if width <= 0 or height <= 0:
            width = max(12, int(widget_w or 220) // 10)
            height = max(12, int(widget_h or 140) // 10)
        return (root_x + x + max(6, width // 2), root_y + y + max(6, height // 2))

    fallback_w = max(int(widget_w or 220), 220)
    fallback_h = max(int(widget_h or 140), 140)
    return (root_x + fallback_w // 2, root_y + fallback_h // 2)


def _is_inside_dex_ui_region(x: float, y: float, panel_x: int, panel_y: int, panel_w: int, panel_h: int) -> bool:
    return panel_x <= x <= panel_x + panel_w and panel_y <= y <= panel_y + panel_h


def _glide_cursor(target, window, bounds):
    """Move without clicks, giving control back on window changes or manual movement."""
    if not pyautogui:
        return False
    start = tuple(pyautogui.position())
    end = tuple(map(round, target))
    duration = min(1.15, 0.55 + math.dist(start, end) / 2400)
    previous = start
    began = time.monotonic()
    while True:
        if active_bounds() != (window, bounds):
            return False
        if math.dist(tuple(pyautogui.position()), previous) > 12:
            return False
        t = min(1.0, (time.monotonic() - began) / duration)
        progress = t * t * (3 - 2 * t)
        previous = tuple(round(a + (b - a) * progress) for a, b in zip(start, end))
        pyautogui.moveTo(*previous, _pause=False)
        if t >= 1:
            return math.dist(tuple(pyautogui.position()), end) <= 2
        time.sleep(0.012)


# ── SoundManager ─────────────────────────────────────────────────────────────
import subprocess as _sp

def _resolve_sfx_dir() -> Path:
    return BASE_DIR / "SFX"


_SFX_DIR = _resolve_sfx_dir()
_HUD_FILE = _SFX_DIR / "HUD.mp3"
_START_FILE = _SFX_DIR / "Start.mp3"
_THINK_FILE = _SFX_DIR / "Think.mp3"
_DONE_FILE = _SFX_DIR / "Done.mp3"
_ERROR_FILE = _SFX_DIR / "Error.mp3"


class SoundManager:
    def __init__(self):
        self._enabled = True
        self._ambient_proc = None
        self._volume = 0.20
        self._ambient_stop = None
        self._ambient_thread = None
        self._foreground_proc = None
        self._foreground_stop = None
        self._foreground_thread = None
        self._foreground_tag = ""
        self._all_sound_procs = set()
        self._lock = threading.RLock()

    @staticmethod
    def _terminate_process(proc):
        if not proc:
            return
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=0.6)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=0.3)
            except Exception:
                pass

    def _start_sound_proc(self, path: Path, volume: float):
        # Windows: use PowerShell to play MP3 asynchronously
        vol_pct = max(0, min(100, int(volume * 100)))
        script = (
            f"Add-Type -AssemblyName presentationCore; "
            f"$p = New-Object System.Windows.Media.MediaPlayer; "
            f"$p.Open([System.Uri]'{str(path).replace(chr(92), '/')}'); "
            f"$p.Volume = {vol_pct/100:.2f}; "
            f"$p.Play(); "
            f"Start-Sleep -Seconds 300"
        )
        proc = _sp.Popen(
            ["powershell", "-WindowStyle", "Hidden", "-Command", script],
            stdout=_sp.DEVNULL,
            stderr=_sp.DEVNULL,
        )
        with self._lock:
            self._all_sound_procs.add(proc)
        return proc

    def _forget_process(self, proc):
        if not proc:
            return
        with self._lock:
            self._all_sound_procs.discard(proc)

    def start_ambient(self):
        if not _HUD_FILE.exists():
            return
        with self._lock:
            if not self._enabled:
                return
            if self._foreground_proc and self._foreground_proc.poll() is None:
                return
            if self._ambient_thread and self._ambient_thread.is_alive():
                return
            stop_event = threading.Event()
            worker = threading.Thread(
                target=self._loop_ambient,
                args=(stop_event,),
                daemon=True,
            )
            self._ambient_stop = stop_event
            self._ambient_thread = worker
        worker.start()

    def _loop_ambient(self, stop_event: threading.Event):
        while not stop_event.is_set():
            with self._lock:
                if not self._enabled or self._ambient_stop is not stop_event:
                    break
                volume = self._volume
            try:
                proc = self._start_sound_proc(_HUD_FILE, volume)
            except Exception:
                break

            with self._lock:
                if self._ambient_stop is not stop_event or not self._enabled:
                    self._terminate_process(proc)
                    self._forget_process(proc)
                    break
                self._ambient_proc = proc

            while proc.poll() is None and not stop_event.wait(0.2):
                pass

            if stop_event.is_set():
                self._terminate_process(proc)

            with self._lock:
                if self._ambient_proc is proc:
                    self._ambient_proc = None
            if proc.poll() is not None:
                self._forget_process(proc)

            if stop_event.is_set():
                break
            time.sleep(0.2)

        with self._lock:
            if self._ambient_stop is stop_event:
                self._ambient_stop = None
            if self._ambient_thread and self._ambient_thread.ident == threading.get_ident():
                self._ambient_thread = None

    def _stop_ambient(self):
        with self._lock:
            stop_event = self._ambient_stop
            proc = self._ambient_proc
            self._ambient_stop = None
            self._ambient_thread = None
            self._ambient_proc = None
        if stop_event:
            stop_event.set()
        self._terminate_process(proc)
        self._forget_process(proc)

    def _stop_foreground(self):
        with self._lock:
            stop_event = self._foreground_stop
            proc = self._foreground_proc
            self._foreground_stop = None
            self._foreground_thread = None
            self._foreground_proc = None
            self._foreground_tag = ""
        if stop_event:
            stop_event.set()
        self._terminate_process(proc)
        self._forget_process(proc)

    def _play_foreground(
        self,
        path: Path,
        tag: str,
        loop: bool = False,
        volume_factor: float = 1.0,
        pause_ambient: bool = True,
    ):
        if not path.exists():
            return
        with self._lock:
            if not self._enabled:
                return
            if loop and self._foreground_tag == tag and self._foreground_thread and self._foreground_thread.is_alive():
                return
            base_volume = self._volume
        if pause_ambient:
            self._stop_ambient()
        self._stop_foreground()

        stop_event = threading.Event()
        worker = threading.Thread(
            target=self._foreground_worker,
            args=(
                path,
                tag,
                stop_event,
                loop,
                max(0.0, min(1.0, base_volume * volume_factor)),
                pause_ambient,
            ),
            daemon=True,
        )
        with self._lock:
            self._foreground_stop = stop_event
            self._foreground_thread = worker
            self._foreground_tag = tag
        worker.start()

    def _foreground_worker(
        self,
        path: Path,
        tag: str,
        stop_event: threading.Event,
        loop: bool,
        volume: float,
        resume_ambient: bool,
    ):
        while not stop_event.is_set():
            try:
                proc = self._start_sound_proc(path, volume)
            except Exception:
                break

            with self._lock:
                if self._foreground_stop is not stop_event or not self._enabled:
                    self._terminate_process(proc)
                    self._forget_process(proc)
                    break
                self._foreground_proc = proc

            while proc.poll() is None and not stop_event.wait(0.12):
                pass

            if stop_event.is_set():
                self._terminate_process(proc)

            with self._lock:
                if self._foreground_proc is proc:
                    self._foreground_proc = None
            if proc.poll() is not None:
                self._forget_process(proc)

            if not loop or stop_event.is_set():
                break
            time.sleep(0.08)

        with self._lock:
            if self._foreground_stop is stop_event:
                self._foreground_stop = None
                self._foreground_thread = None
                self._foreground_tag = ""
            should_restart = resume_ambient and self._enabled and self._foreground_stop is None
        if should_restart:
            self.start_ambient()

    def play_startup(self):
        self._play_foreground(_START_FILE, tag="start", loop=False, volume_factor=0.95)

    def play_notification(self):
        if self._enabled and os.name == "nt":
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)

    def play_success(self):
        self._play_foreground(
            _DONE_FILE,
            tag="done",
            loop=False,
            volume_factor=0.68,
            pause_ambient=False,
        )

    def play_error(self):
        self._play_foreground(_ERROR_FILE, tag="error", loop=False, volume_factor=0.95)

    def start_thinking(self):
        self._play_foreground(
            _THINK_FILE,
            tag="think",
            loop=True,
            volume_factor=0.82,
            pause_ambient=False,
        )

    def stop_thinking(self):
        with self._lock:
            is_thinking = self._foreground_tag == "think"
        if is_thinking:
            self._stop_foreground()

    def toggle(self) -> bool:
        self.set_enabled(not self._enabled)
        return self._enabled

    def set_enabled(self, enabled: bool):
        enabled = bool(enabled)
        with self._lock:
            self._enabled = enabled
        if enabled:
            self.start_ambient()
        else:
            self._stop_ambient()
            self._stop_foreground()

    def set_volume(self, volume: float):
        with self._lock:
            self._volume = max(0.0, min(1.0, float(volume)))
            fg_tag = self._foreground_tag
            can_restart_ambient = self._enabled and not fg_tag
        if fg_tag == "think":
            self._stop_foreground()
            self.start_thinking()
        elif can_restart_ambient:
            self._stop_ambient()
            self.start_ambient()

    def stop_all(self):
        with self._lock:
            self._enabled = False
            ambient_stop = self._ambient_stop
            foreground_stop = self._foreground_stop
            procs = {
                proc
                for proc in (
                    self._ambient_proc,
                    self._foreground_proc,
                    *self._all_sound_procs,
                )
                if proc
            }
            self._ambient_stop = None
            self._ambient_thread = None
            self._ambient_proc = None
            self._foreground_stop = None
            self._foreground_thread = None
            self._foreground_proc = None
            self._foreground_tag = ""
            self._all_sound_procs.clear()
        if ambient_stop:
            ambient_stop.set()
        if foreground_stop:
            foreground_stop.set()
        for proc in procs:
            self._terminate_process(proc)

    def get_volume(self) -> float:
        return self._volume


# ─────────────────────────────────────────────────────────────────────────────

class DexUI:
    def __init__(self):
        self._ui_thread_id = threading.get_ident()
        self.root = tk.Tk()
        self.root.title("D.E.X")
        self.root.update_idletasks()

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        margin_x = max(24, int(sw * 0.025))
        margin_y = max(54, int(sh * 0.055))
        self.W = min(max(640, sw - margin_x), sw, W_TARGET)
        self.H = min(max(520, sh - margin_y), sh, H_TARGET)
        _geo = f"{self.W}x{self.H}+{(sw-self.W)//2}+{max(0, (sh-self.H)//2 - 8)}"
        self.root.geometry(_geo)
        self.root.minsize(min(self.W, 1100), min(self.H, 720))
        self.root.resizable(True, True)
        self.root.configure(bg=C_BG)
        self._hide_windows_titlebar()
        self._apply_windows_titlebar_theme()
        self.root.attributes('-topmost', True)
        self.root.lift()
        self.root.focus_force()
        # macOS window manager bazen geometry'yi override eder, tekrar zorla.
        for delay in (80, 220, 600, 1200):
            self.root.after(delay, self._force_startup_size)
        # Birkaç saniye sonra topmost'u kapat (normal davranış)
        self.root.after(3000, lambda: self.root.attributes('-topmost', False))

        self._window_geometry = _geo
        self._normal_size = (self.W, self.H)
        self._hidden = False
        self._dragging_window = False
        self._drag_after_id = None

        self._set_layout_metrics(self.W, self.H)

        # ── State ────────────────────────────────────────────────────────────
        self.speaking        = False
        self.user_speaking   = False
        self.local_only = bool(load_app_config().get("local_only", False))
        self.online = False
        self.microphone_peak = 0
        self.on_mode_change = None
        self.on_speaker_test = None
        self.muted           = False
        self.paused          = False
        self.tick            = 0
        self.status_blink    = True
        self._dex_state      = "INITIALISING"
        self._user_speaking_until = 0.0

        # ── Health overlay ───────────────────────────────────────────────────
        self._health_visible  = False
        self._health_query    = "all"
        self._health_display  = ""
        self._health_hide_job = None
        self._weather_card = {}
        self._prayer_data = {}
        self._brief_due = 0
        self._brief_day = None
        self._panel_focus = ""
        self._panel_focus_until = 0.0
        self._brief_refresh_busy = False
        self._started_at = time.time()
        self._settings_open = False
        self._settings_tab = "settings"
        self._debug_entries = deque(maxlen=160)
        self._startup_sfx_played = False
        self._settings_geometry = {
            "btn_x": 14,
            "btn_y": 12,
            "btn_w": 250,
            "btn_h": 46,
            "panel_x": 14,
            "panel_y": HDR_H + 10,
            "panel_w": 430,
            "panel_h": 480,
        }
        self.setup_frame = None
        self.api_entry = None
        self.youtube_api_entry = None
        self.youtube_handle_entry = None

        # ── Callbacks ────────────────────────────────────────────────────────
        self.on_text_command = None
        self.on_pause_toggle = None
        self.on_stop_command = None
        self.on_voice_change = None
        self.on_microphone_change = None
        self.on_effects_state_change = None
        self.on_solve_question = None
        self.on_inline_write = None
        self._solve_in_progress = False
        self._inline_write_lock = threading.Lock()
        self._global_keyboard_events = queue.Queue()

        # ── Voice ────────────────────────────────────────────────────────────
        self._current_voice = self._load_voice()
        self.selected_microphone_id = "system-default"
        self._microphone_options = {}

        # ── Sound ────────────────────────────────────────────────────────────
        self.sound = SoundManager()

        # ── Stats ────────────────────────────────────────────────────────────
        self._stats      = {'cpu': 0.0, 'ram': 0.0, 'disk': 0.0,
                            'battery': 100.0, 'net_up': 0.0, 'net_down': 0.0}
        self._cpu_hist   = [0.0] * 24
        self._last_net   = psutil.net_io_counters()
        self._last_net_t = time.time()
        # ── Typing ───────────────────────────────────────────────────────────
        self.typing_queue = deque()
        self.is_typing    = False

        # ── Canvas ───────────────────────────────────────────────────────────
        self.bg = tk.Canvas(self.root, width=self.W, height=self.H,
                            bg=C_BG, highlightthickness=0)
        self.bg.place(x=0, y=0)

        # ── Log ──────────────────────────────────────────────────────────────
        self.log_frame = tk.Frame(self.root, bg="#030e0e",
                                  highlightbackground=C_MID,
                                  highlightthickness=1)
        self.log_frame.place(x=self.CHAT_X, y=self.CHAT_Y,
                             width=self.CHAT_W, height=self.CHAT_H)
        self.log_text = tk.Text(
            self.log_frame, fg=C_TEXT, bg="#030e0e",
            insertbackground=C_TEXT, borderwidth=0,
            wrap="word", font=font_body(12), padx=12, pady=8)
        self.log_text.pack(fill="both", expand=True)
        self.log_text.configure(state="disabled")
        self.log_text.tag_config("you", foreground="#d0f0ee")
        self.log_text.tag_config("ai",  foreground=C_PRI)
        self.log_text.tag_config("sys", foreground=C_GOLD)
        self.log_text.tag_config("err", foreground=C_RED)

        self._build_input_bar(self.CHAT_W)
        self._build_mute_button()
        self._build_pause_button()
        self._build_shutdown_button()
        self._build_window_controls()
        self._build_save_session_button()
        self._build_restore_session_button()
        self._build_settings_panel()
        self._build_voice_selector(self._audio_page)
        self._build_microphone_selector(self._audio_page)
        self._build_sfx_button(self._audio_page)
        self._build_fx_slider(self._audio_page)
        self._layout_settings_controls()
        self._place_layout_widgets()

        # Header drag; clicking the center toggles pause.
        self.bg.bind("<ButtonPress-1>", self._on_bg_button_press)
        self.bg.bind("<B1-Motion>", self._on_bg_button_move)
        self.bg.bind("<ButtonRelease-1>", self._on_bg_button_release)

        self.root.bind("<F4>",        lambda e: self._toggle_mute())
        self.root.bind("<Control-m>", lambda e: self._toggle_mute())
        self.root.bind("<Escape>", self._escape_settings)
        self.root.bind("<F5>",        lambda e: self._toggle_pause())
        self.root.bind("<F6>", lambda e: self._toggle_mode())
        from phone_panel import show_phone, restore_phone
        self.root.after(2000,lambda: restore_phone(self))
        self.root.bind("<F8>",lambda e: show_phone(self))
        self.root.bind("<F7>", lambda e: self.on_speaker_test and self.on_speaker_test())

        self._effects_active = None
        self._sync_sound_state()
        self.root.after(180, self._play_startup_sfx_once)
        self._kick_brief_refresh()
        self._animate()
        self.root.protocol("WM_DELETE_WINDOW", self._shutdown)
        
        # Numlock '-' tuşu için global keyboard listener başlat
        self._start_global_keyboard_listener()

    def _apply_windows_titlebar_theme(self):
        if os.name != "nt":
            return
        try:
            self.root.update_idletasks()
            hwnd = self._get_windows_frame_handle()
            enabled = ctypes.c_int(1)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(enabled), ctypes.sizeof(enabled)
                )

            # COLORREF is 0x00bbggrr.
            caption = ctypes.c_int(0x000c0c02)
            text = ctypes.c_int(0x00c0d400)
            border = ctypes.c_int(0x00626a00)
            for attr, value in ((35, caption), (36, text), (34, border)):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
                )
        except Exception:
            pass

    def _get_windows_frame_handle(self) -> int:
        frame = self.root.tk.call("wm", "frame", self.root._w)
        return int(str(frame), 0)

    def _get_windows_drag_api(self):
        user32 = getattr(self, "_windows_drag_api", None)
        if user32 is None:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            user32.GetCursorPos.restype = wintypes.BOOL
            user32.GetWindowRect.argtypes = [
                wintypes.HWND,
                ctypes.POINTER(wintypes.RECT),
            ]
            user32.GetWindowRect.restype = wintypes.BOOL
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.SetWindowPos.restype = wintypes.BOOL
            self._windows_drag_api = user32
        return user32

    def _hide_windows_titlebar(self):
        """Remove the native caption while retaining a normal, non-fullscreen window."""
        if os.name != "nt":
            return
        try:
            self.root.update_idletasks()
            hwnd = self._get_windows_frame_handle()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, -16)
            style &= ~0x00C00000  # WS_CAPTION
            ctypes.windll.user32.SetWindowLongW(hwnd, -16, style)
            ctypes.windll.user32.SetWindowPos(
                hwnd,
                None,
                0,
                0,
                0,
                0,
                0x0037,  # SWP_FRAMECHANGED | no move/size/z-order/activation
            )
        except Exception as e:
            print(f"[UI] Başlık çubuğu kaldırılamadı: {e}")

    def _force_startup_size(self):
        if self.root.state() != "normal" or getattr(self,"_window_interacted",False):
            return
        self.root.geometry(self._window_geometry)
        self.root.update_idletasks()
        self._sync_window_size()

    def _set_layout_metrics(self, width: int, height: int):
        self.W = int(width)
        self.H = int(height)
        self.LEFT_W = min(LEFT_W_T, int(self.W * 0.23))
        self.RIGHT_W = min(RIGHT_W_T, int(self.W * 0.25))
        center_w = self.W - self.LEFT_W - self.RIGHT_W
        orb_area_h = self.H - HDR_H - CONTROL_H - FOOTER_H - 24
        self.FCX = self.LEFT_W + center_w // 2
        self.FCY = HDR_H + orb_area_h // 2 + 6
        self.FACE = min(int(orb_area_h * 0.90), int(center_w * 0.86), 860)

        self.CENTER_X0 = self.LEFT_W
        self.CENTER_X1 = self.W - self.RIGHT_W
        self.CTRL_X = self.LEFT_W + 18
        self.CTRL_Y = HDR_H + orb_area_h + 2
        self.CTRL_W = center_w - 36
        self.CHAT_PANEL_X = self.W - self.RIGHT_W + 8
        self.CHAT_PANEL_Y = HDR_H + 8
        self.CHAT_PANEL_W = self.RIGHT_W - 14
        self.CHAT_PANEL_H = self.H - HDR_H - FOOTER_H - 16
        self.CHAT_X = self.CHAT_PANEL_X + 10
        self.CHAT_Y = self.CHAT_PANEL_Y + 40
        self.CHAT_W = self.CHAT_PANEL_W - 20
        self.CHAT_H = self.CHAT_PANEL_H - 96
        self.CHAT_INPUT_Y = self.CHAT_PANEL_Y + self.CHAT_PANEL_H - INPUT_H - 10

    # ── Social bar ───────────────────────────────────────────────────────────
    def _draw_toggle_visibility_button(self, hover: bool = False):
        c = self._toggle_visibility_canvas
        size = int(c["width"])
        c.delete("all")
        outline = C_BLUE if hover else C_DIM
        fill = "#061514" if hover else C_BG
        c.create_rectangle(0, 0, size, size, fill=fill, outline=outline, width=1)
        c.create_text(size // 2, size // 2, text="◉", fill=C_TEXT if not getattr(self, "_hidden", False) else C_RED, font=font_body_bold(14))

    def _toggle_visibility(self):
        # Note: override-redirect prevents iconify(). Use voice command: "dex gizlen" or "dex görün"
        self.write_log("💬 Sesle: 'Dex gizlen' veya 'Dex görün' komutlarını kullanın.")

    def hide_app(self):
        """Hide the window while keeping Dex running in the background."""
        try:
            self.root.withdraw()
            self._hidden = True
            self.write_log("SYS: Dex arka planda gizlendi.")
            print("[UI] hide_app tamamlandi - withdraw()")
        except Exception as e:
            self.write_log(f"ERR: Hide islemi basarisiz: {str(e)}")
            print(f"[UI] hide_app hatasi: {e}")

    def show_app(self):
        """Show app as a borderless, non-fullscreen Windows window."""
        try:
            self.root.title("D.E.X - Digital Executive System")
            if self.root.state()=="zoomed":
                self.root.state("normal")
            self.root.update_idletasks()
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            x = max(0, (screen_width - self.W) // 2)
            y = max(0, (screen_height - self.H) // 2)
            self.root.geometry(f"{self.W}x{self.H}+{x}+{y}")
            self._window_geometry = f"{self.W}x{self.H}+{x}+{y}"
            self.root.deiconify()
            self._hide_windows_titlebar()
            self._apply_windows_titlebar_theme()
            try:
                self.root.attributes('-alpha', 1.0)
            except Exception:
                pass
            try:
                self.root.lift()
            except Exception:
                pass
            try:
                self.root.focus_force()
            except Exception:
                pass
            try:
                hwnd = self.root.winfo_id()
                ctypes.windll.user32.ShowWindow(hwnd, 5)  # SW_SHOW
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            self._hidden = False
            self.write_log("SYS: Dex gorunur duruma getirildi.")
            print("[UI] show_app tamamlandi - normal taskbar window")
        except Exception as e:
            import traceback
            self.write_log(f"ERR: Show islemi basarisiz: {str(e)}")
            print(f"[UI] show_app hatasi: {e}")
            traceback.print_exc()
            try:
                self.root.deiconify()
                self.root.title("D.E.X - Digital Executive System")
                self._hide_windows_titlebar()
                self._apply_windows_titlebar_theme()
                self.root.lift()
                self.root.attributes('-alpha', 1.0)
            except Exception:
                pass
    def _bring_to_front(self):
        try:
            import ctypes
            hwnd = self.root.winfo_id()
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    # ── Voice ─────────────────────────────────────────────────────────────────
    def _load_voice(self) -> str:
        try:
            return str(load_app_config().get("voice", "Charon") or "Charon")
        except Exception:
            return "Charon"

    # ── Shutdown button (sağ alt, büyük) ────────────────────────────────────
    def _build_shutdown_button(self):
        BW, BH = 130, 36
        self._shutdown_canvas = tk.Canvas(
            self.root, width=BW, height=BH,
            bg=C_BG, highlightthickness=0, cursor="hand2")
        self._shutdown_canvas.bind("<Button-1>", lambda e: self._shutdown())
        self._draw_shutdown_button()

    def _draw_shutdown_button(self):
        c = self._shutdown_canvas
        BW, BH = 130, 36
        c.delete("all")
        # Köşe braket stili
        bl = 8
        for bx, by, sx, sy in [(0, 0, 1, 1), (BW, 0, -1, 1),
                                (0, BH, 1, -1), (BW, BH, -1, -1)]:
            c.create_line(bx, by, bx+sx*bl, by, fill=C_RED, width=2)
            c.create_line(bx, by, bx, by+sy*bl, fill=C_RED, width=2)
        c.create_text(BW//2, BH//2, text="⏻ KAPA",
                      fill=C_RED, font=font_display(10))

    def _build_window_controls(self):
        self._window_controls = []
        self._window_interacted = False
        self._size_job = None
        self._maximized = False
        for kind,callback in (("minimize",self._minimize_window),
                              ("maximize",self._toggle_maximize),("close",self._shutdown)):
            button = tk.Canvas(self.root,width=46,height=36,highlightthickness=0,
                               bd=0,bg="#010a0a",cursor="hand2")
            self._window_controls.append((button,kind))
            button.bind("<Enter>",lambda e,k=kind:self._paint_window_control(e.widget,k,True))
            button.bind("<Leave>",lambda e,k=kind:self._paint_window_control(e.widget,k))
            button.bind("<ButtonRelease-1>",lambda e,fn=callback:fn() if 0<=e.x<46 and 0<=e.y<36 else None)
            self._paint_window_control(button,kind)
        self.root.bind("<Configure>",self._window_configured,add="+")
        self.root.bind("<Map>",self._window_configured,add="+")
        self.bg.bind("<Double-Button-1>",self._header_double_click)

    def _paint_window_control(self,c,kind,hover=False):
        c.delete("all")
        bg = ("#c72d44" if kind=="close" else "#173437") if hover else "#010a0a"
        c.configure(bg=bg)
        color = "#ffffff" if hover else "#b9dbd8"
        if kind=="minimize":
            c.create_line(17,18,30,18,fill=color)
        elif kind=="close":
            c.create_line(17,12,29,24,fill=color,width=1.5)
            c.create_line(29,12,17,24,fill=color,width=1.5)
        elif self._maximized:
            c.create_rectangle(20,11,30,21,outline=color)
            c.create_rectangle(17,14,27,24,outline=color,fill=bg)
        else:
            c.create_rectangle(17,12,29,24,outline=color)

    def _window_configured(self,event):
        if event.widget is self.root and self._size_job is None:
            self._size_job = self.root.after_idle(self._sync_window_size)

    def _sync_window_size(self):
        self._size_job = None
        state = self.root.state()
        if state not in ("normal","zoomed"):
            return
        self._maximized = state=="zoomed"
        self._paint_window_control(*self._window_controls[1])
        size = self.root.winfo_width(),self.root.winfo_height()
        if min(size)>1 and size!=(self.W,self.H):
            self._resize_surface(*size)

    def _minimize_window(self):
        self._window_interacted = True
        self.root.attributes("-topmost",False)
        self.root.iconify()

    def _toggle_maximize(self):
        self._window_interacted = True
        self.root.state("normal" if self.root.state()=="zoomed" else "zoomed")

    def _header_double_click(self,event):
        if event.y<=HDR_H:
            self._toggle_maximize()
            return "break"

    def _build_settings_panel(self):
        geo = self._settings_geometry
        self._settings_btn_canvas = tk.Canvas(
            self.root,
            width=geo["btn_w"],
            height=geo["btn_h"],
            bg=C_BG,
            highlightthickness=0,
            cursor="hand2",
        )
        self._settings_btn_canvas.place(x=geo["btn_x"], y=geo["btn_y"])
        self._settings_btn_canvas.bind("<Button-1>", lambda e: self._toggle_settings_panel())
        self._draw_settings_button()

        panel = self._settings_panel = tk.Frame(self.root, bg="#081719",
                                                highlightbackground="#265052", highlightthickness=1)
        self._pref_label(panel, "Ayarlar", 22, "#e5f7f6", True).place(x=18,y=13)
        self._pref_button(panel,"Güncellemeler",lambda:self.updates.check(True)).place(relx=1,x=-204,y=13,width=140,height=32)
        self._pref_button(panel,"×",self._toggle_settings_panel).place(relx=1,x=-54,y=13,width=36,height=32)
        self._pages = {}
        self._tabs = {}
        for index,(key,title) in enumerate((("settings","Genel"),("audio","Ses"),("location","Konum"),("session","Oturum"),("debug","Günlük"))):
            self._pages[key] = tk.Frame(panel,bg="#081719")
            tab = self._pref_button(panel,title,lambda k=key:self._set_settings_tab(k))
            tab.place(x=15+index*81,y=57,width=76,height=34)
            self._tabs[key] = tab
        self._audio_page = self._pages["audio"]
        self._build_general_settings()
        location = self._pages["location"]
        self._pref_label(location,"Otomatik konum",18,"#e5f7f6",True).pack(anchor="w",pady=(6,8))
        self._pref_label(location,"Hava durumu ve namaz vakitleri aynı Windows konumunu kullanır. IP tahmini daha az güvenilirdir.",14,wrap=365).pack(anchor="w")
        card = self._pref_card(location)
        card.pack(fill="x",pady=16)
        self._place_label = self._pref_label(card,"Konum bekleniyor…",15,"#62ebca",True,wrap=350)
        self._place_label.pack(anchor="w",padx=12,pady=(12,6))
        self._place_detail = self._pref_label(card,"",14,wrap=350)
        self._place_detail.pack(anchor="w",padx=12,pady=(0,12))
        self._pref_button(location,"Konumu yeniden algıla",lambda:self._kick_brief_refresh(True),True).pack(fill="x",ipady=8)
        self._pref_button(location,"Windows konum ayarları",lambda:os.startfile("ms-settings:privacy-location")).pack(fill="x",ipady=8,pady=8)
        session = self._pages["session"]
        self._pref_label(session,"Çalışma oturumu",18,"#e5f7f6",True).pack(anchor="w",pady=(6,8))
        self._pref_label(session,"Açık uygulamaları kaydet ve daha sonra yeniden aç. Kaydedilmemiş belge içerikleri bu kayda dahil edilmez.",
                         14,wrap=365).pack(anchor="w")
        block = self._pref_card(session)
        block.pack(fill="x",pady=18)
        self._pref_label(block,"SON KAYIT",12,"#5fe5cf",True).pack(anchor="w",padx=14,pady=(14,4))
        self._session_status_label = self._pref_label(block,"",14,"#dae9eb",wrap=344)
        self._session_status_label.pack(anchor="w",padx=14,pady=(0,15))
        self._pref_button(session,"Oturumu kaydet",self._on_save_session,True).pack(fill="x",ipady=8)
        self._pref_button(session,"Kaydı geri yükle",self._on_restore_session).pack(fill="x",ipady=8,pady=9)
        debug = self._pages["debug"]
        self._pref_label(debug,"Sistem günlüğü",16,"#dae9eb",True).pack(anchor="w",pady=(0,10))
        self._debug_text = tk.Text(debug,fg="#bed7d9",bg="#041013",borderwidth=0,wrap="word",
                                   font=("Consolas",-13),padx=10,pady=10,highlightthickness=0)
        scrollbar = tk.Scrollbar(debug,command=self._debug_text.yview)
        scrollbar.pack(side="right",fill="y")
        self._debug_text.configure(yscrollcommand=scrollbar.set)
        self._debug_text.pack(fill="both",expand=True)
        for tag,color in (("info","#bde1dc"),("warn","#ebcb80"),("err","#ff8888")):
            self._debug_text.tag_config(tag,foreground=color)
        self._draw_settings_tabs()
        self._render_debug_logs()
        self._refresh_settings_status()

    @staticmethod
    def _pref_label(parent,text,size=14,color="#9bbabc",bold=False,wrap=0):
        return tk.Label(parent,text=text,bg=parent["bg"],fg=color,anchor="w",justify="left",
                        font=("Segoe UI",-size,"bold" if bold else "normal"),wraplength=wrap,
                        padx=0,pady=0,bd=0)

    @staticmethod
    def _pref_card(parent):
        return tk.Frame(parent,bg="#102629",highlightthickness=1,highlightbackground="#1c383c")

    @staticmethod
    def _pref_button(parent,text,command,primary=False):
        return tk.Button(parent,text=text,command=command,bg="#5fe5cf" if primary else "#173439",
                         fg="#06211e" if primary else "#d5ebe9",font=("Segoe UI",-14,"bold"),
                         activebackground="#88efdd",activeforeground="#092421",cursor="hand2",
                         relief="flat",overrelief="flat",bd=0,highlightthickness=0)

    def _build_general_settings(self):
        from phone_panel import show_phone
        page = self._pages["settings"]
        mode = self._pref_card(page)
        mode.place(x=0,y=0,relwidth=1,height=88)
        self._pref_label(mode,"Çalışma modu",15,"#e5f7f6",True).place(x=13,y=10)
        self._mode_text = self._pref_label(mode,"",12,"#7bdacb")
        self._mode_text.place(relx=1,x=-13,y=11,anchor="ne")
        self._mode_choices = []
        for i,name in enumerate(("Otomatik","Yalnızca yerel")):
            b = self._pref_button(mode,name,lambda local=bool(i):self._toggle_mode() if self.local_only!=local else None)
            b.place(relx=i/2,x=12-i*10,y=40,relwidth=.5,width=-15,height=34)
            self._mode_choices.append(b)
        for y,name,detail,action,callback in (
                (98,"Windows ile başlat","Oturum açtığımda Dex çalışsın.","",self._change_startup),
                (174,"Telefon kumandası","Android ve tarayıcı erişimi","Yönet  ·  F8",lambda:show_phone(self))):
            card = self._pref_card(page)
            card.place(x=0,y=y,relwidth=1,height=66)
            self._pref_label(card,name,15,"#e5f7f6",True).place(x=13,y=9)
            self._pref_label(card,detail,13).place(x=13,y=34)
            btn = self._pref_button(card,action,callback)
            btn.place(relx=1,x=-116,y=15,width=103,height=34)
            if not action:
                self._startup_btn = btn
        keys = self._pref_card(page)
        keys.place(x=0,y=250,relwidth=1,height=90)
        self._pref_label(keys,"Bağlı hizmetler",15,"#e5f7f6",True).place(x=13,y=9)
        self._settings_status_primary = self._pref_label(keys,"",13)
        self._settings_status_primary.place(x=13,y=34)
        self._settings_status_secondary = self._pref_label(keys,"",13)
        self._settings_status_secondary.place(x=13,y=55,relwidth=1,width=-136)
        self._pref_button(keys,"API ayarları",self._open_api_settings).place(relx=1,x=-116,y=26,width=103,height=35)
        self._update_mode_choices()

    def _change_startup(self):
        import dex_startup
        try:
            dex_startup.configure(not dex_startup.enabled())
        except Exception as exc:
            self.write_log(f"ERR: Başlangıç ayarı değiştirilemedi. {exc}")
        self._refresh_settings_status()

    def _update_mode_choices(self):
        if not hasattr(self,"_mode_choices"):
            return
        for i,btn in enumerate(self._mode_choices):
            active = self.local_only==bool(i)
            btn.configure(bg="#5fe5cf" if active else "#183539",fg="#06211e" if active else "#c2d4d7")
        self._mode_text.configure(text="●  Çevrimiçi" if self.online and not self.local_only else "●  Yerel")

    def _draw_settings_button(self):
        c = self._settings_btn_canvas
        c.delete("all")
        self._update_mode_choices()
        c.create_rectangle(0,0,249,45,fill="#102629" if self._settings_open else "#071718",outline="#245654")
        for y,dx in ((15,24),(23,34),(31,27)):
            c.create_line(18,y,42,y,fill="#70e5d2",width=2)
            c.create_oval(dx-3,y-3,dx+3,y+3,fill="#70e5d2",outline="#092323")
        c.create_text(55,14,text="Ayarlar",fill="#def3ef",font=("Segoe UI",-15,"bold"),anchor="w")
        c.create_text(55,32,text=self._mode_badge(),fill="#91baba",font=("Segoe UI",-12),anchor="w")
        c.create_text(228,21,text="⌃" if self._settings_open else "⌄",fill="#70e5d2",font=("Segoe UI",-18))

    def _toggle_settings_panel(self):
        self._settings_open = not self._settings_open
        if self._settings_open:
            self._refresh_settings_status()
        self._draw_settings_button()
        self._place_layout_widgets()

    def _draw_settings_tabs(self):
        for key,btn in self._tabs.items():
            active = self._settings_tab==key
            btn.configure(fg="#62ebca" if active else "#96b6b8",bg="#123d3b" if active else "#102629")
            if active:
                self._pages[key].place(x=17,y=110,relwidth=1,width=-34,relheight=1,height=-125)
                self._pages[key].lift()
            else:
                self._pages[key].place_forget()

    def _set_settings_tab(self,tab):
        self._settings_tab = tab
        if tab=="location":
            self._show_location_status()
        self._draw_settings_tabs()

    def _layout_settings_controls(self):
        page = self._audio_page
        for y,title,widget in ((0,"Asistan sesi",self._voice_menu),(75,"Mikrofon",self._microphone_menu)):
            self._pref_label(page,title,14,"#dae9eb",True).place(x=0,y=y)
            widget.configure(anchor="w",font=("Segoe UI",-14),fg="#d7f3ed",bg="#123034",
                             highlightbackground="#245054",activebackground="#1e494b",activeforeground="#defffb")
            widget.place(x=0,y=y+26,relwidth=1,height=37)
        self._pref_label(page,"Ses efektleri",15,"#dae9eb",True).place(x=0,y=164)
        self._sfx_canvas.place(relx=1,x=-98,y=156)
        self._volume_label.configure(font=("Segoe UI",-14),fg="#98bdbd")
        self._volume_label.place(x=0,y=204)
        self._volume_scale.configure(troughcolor="#245054",sliderrelief="flat",bg="#5fe5cf",sliderlength=18,width=14)
        self._volume_scale.place(x=0,y=235,relwidth=1,height=14)
        self._volume_scale.bind("<ButtonRelease-1>",self._save_effects_volume)
        self._volume_scale.bind("<KeyRelease>",self._save_effects_volume)
        self._pref_button(page,"Hoparlörü test et   ·   F7",lambda:self.on_speaker_test and self.on_speaker_test()).place(x=0,y=289,relwidth=1,height=42)

    def _save_effects_volume(self,event=None):
        save_app_config({"effects_volume":self.sound.get_volume()})

    def _refresh_settings_status(self):
        import dex_startup
        cfg = load_app_config()
        for label,name,ready in (
                (self._settings_status_primary,"Gemini",cfg.get("gemini_api_key")),
                (self._settings_status_secondary,"YouTube",cfg.get("youtube_api_key") and cfg.get("youtube_channel_handle"))):
            label.configure(text=name+("  ·  Yapılandırıldı" if ready else "  ·  Ayar gerekli"),
                            fg="#89d9c2" if ready else "#e9bf86")
        try:
            enabled = dex_startup.enabled()
            self._startup_btn.configure(text="●  Açık" if enabled else "○  Kapalı",
                                        fg="#65e5ca" if enabled else "#aec6ca")
        except Exception:
            self._startup_btn.configure(text="Kontrol et")
        self._update_session_restore_status()

    def _on_save_session(self):
        state = save_current_session_state()
        if state and state.get("windows"):
            self.write_log("SYS: Oturum kaydedildi.")
            self._session_status_label.configure(text="Oturum kaydedildi. Geriye dönmeye hazırsınız.")
        else:
            self.write_log("SYS: Oturum kaydı alınamadı.")
            self._session_status_label.configure(text="Oturum kaydı için açık pencereler bulunamadı.")
        self._update_session_restore_status()

    def _on_restore_session(self):
        message = restore_saved_session_state()
        self.write_log(f"SYS: {message}")
        self._session_status_label.configure(text=message)

    def _update_session_restore_status(self):
        if not hasattr(self, "_session_status_label"):
            return
        current = get_session_summary()
        self._session_status_label.configure(text=current)

    def write_debug(self, text: str, level: str = "INFO"):
        clean = " ".join(str(text or "").split())
        if not clean:
            return
        self.root.after(0, self._append_debug_entry, clean, level)

    def _append_debug_entry(self, text: str, level: str = "INFO"):
        stamp = time.strftime("%H:%M:%S")
        lvl = (level or "INFO").upper()
        self._debug_entries.append((lvl, f"[{stamp}] {lvl}: {text}"))
        self._render_debug_logs()

    def _render_debug_logs(self):
        if not hasattr(self, "_debug_text"):
            return
        self._debug_text.configure(state="normal")
        self._debug_text.delete("1.0", tk.END)
        if not self._debug_entries:
            self._debug_text.insert(tk.END, "Henüz günlük kaydı yok.\n", "info")
        else:
            for level, line in self._debug_entries:
                tag = "err" if level == "ERROR" else "warn" if level == "WARN" else "info"
                self._debug_text.insert(tk.END, line + "\n", tag)
        self._debug_text.see(tk.END)
        self._debug_text.configure(state="disabled")

    def _build_fx_slider(self, parent=None):
        parent = parent or self.root
        slider_w = 280
        saved = load_app_config().get("effects_volume")
        if isinstance(saved,(int,float)) and 0<=saved<=1:
            self.sound.set_volume(saved)
        self._volume_label = tk.Label(
            parent,
            text=f"Efekt seviyesi   %{int(self.sound.get_volume() * 100)}",
            fg=C_PRI,
            bg=parent.cget("bg"),
            font=font_body_bold(10),
        )
        self._volume_scale = tk.Scale(
            parent,
            from_=0,
            to=100,
            orient="horizontal",
            length=slider_w,
            showvalue=False,
            resolution=1,
            troughcolor="#071818",
            bg=parent.cget("bg"),
            fg=C_TEXT,
            activebackground=C_PRI,
            highlightthickness=0,
            borderwidth=0,
            sliderlength=18,
            width=10,
            command=self._on_volume_change,
        )
        self._volume_scale.set(int(self.sound.get_volume() * 100))

    def _on_volume_change(self, value):
        try:
            volume = max(0, min(100, int(float(value))))
        except (TypeError, ValueError):
            return
        self._volume_label.configure(text=f"Efekt seviyesi   %{volume}")
        self.sound.set_volume(volume / 100.0)

    def _play_startup_sfx_once(self):
        pass

    def _sync_sound_state(self):
        enabled = self._sfx_on and not self.paused
        self.sound.set_enabled(enabled)
        if enabled and self._dex_state == "THINKING":
            self.sound.start_thinking()
        if enabled != self._effects_active:
            self._effects_active = enabled
            if self.on_effects_state_change:
                threading.Thread(
                    target=self.on_effects_state_change,
                    args=(enabled,),
                    daemon=True,
                ).start()

    def _open_api_settings(self):
        self._show_setup_ui()

    def _close_setup_ui(self):
        if self.setup_frame and self.setup_frame.winfo_exists():
            self.setup_frame.destroy()
        self.setup_frame = None
        self.api_entry = None
        self.youtube_api_entry = None
        self.youtube_handle_entry = None

    # ── SFX toggle ───────────────────────────────────────────────────────────
    def _build_sfx_button(self, parent=None):
        parent = parent or self.root
        BW, BH = 98, 36
        self._sfx_canvas = tk.Canvas(parent, width=BW, height=BH,
                                     bg=parent.cget("bg"), highlightthickness=0, cursor="hand2")
        self._sfx_canvas.bind("<Button-1>", lambda e: self._toggle_sfx())
        self._sfx_on = bool(load_app_config().get("effects_enabled",True))
        self._draw_sfx_button()

    def _draw_sfx_button(self):
        c = self._sfx_canvas
        BW = int(c["width"])
        BH = int(c["height"])
        c.delete("all")
        color = "#5fe5cf" if self._sfx_on else "#90aeb1"
        c.create_text(2,18,text="Açık" if self._sfx_on else "Kapalı",anchor="w",fill=color,font=("Segoe UI",-13))
        c.create_line(63,18,84,18,width=22,capstyle="round",fill=color if self._sfx_on else "#254449")
        x = 84 if self._sfx_on else 63
        c.create_oval(x-8,10,x+8,26,fill="#0a2021" if self._sfx_on else color,outline="")

    def _toggle_sfx(self):
        self._sfx_on = not self._sfx_on
        save_app_config({"effects_enabled":self._sfx_on})
        self._draw_sfx_button()
        self._sync_sound_state()

    # ── Voice selector ───────────────────────────────────────────────────────
    def _build_voice_selector(self, parent=None):
        parent = parent or self.root
        self._voice_var = tk.StringVar(value=self._current_voice)
        self._voice_label = tk.Label(parent, text="VOICE", fg=C_MID, bg=parent.cget("bg"),
                                     font=font_body_bold(8))

        self._voice_menu = tk.OptionMenu(parent, self._voice_var, *VOICES,
                                         command=self._on_voice_select)
        self._voice_menu.config(
            fg=C_PRI, bg=C_PANEL, activeforeground=C_BG,
            activebackground=C_PRI, font=font_body(10),
            borderwidth=0, highlightthickness=1,
            highlightbackground=C_MID, width=12)
        self._voice_menu["menu"].config(
            fg=C_PRI, bg=C_PANEL, font=font_body(10),
            activeforeground=C_BG, activebackground=C_PRI)

    def _on_voice_select(self, voice: str):
        self._current_voice = voice
        save_app_config({"voice": voice})
        if self.on_voice_change:
            threading.Thread(target=self.on_voice_change, args=(voice,), daemon=True).start()

    def _build_microphone_selector(self, parent=None):
        parent = parent or self.root
        self._microphone_var = tk.StringVar(value="Windows varsayılanı")
        self._microphone_label = tk.Label(
            parent,
            text="MIC",
            fg=C_MID,
            bg=parent.cget("bg"),
            font=font_body_bold(8),
        )
        self._microphone_menu = tk.OptionMenu(
            parent,
            self._microphone_var,
            "Windows varsayılanı",
            command=self._on_microphone_select,
        )
        self._microphone_menu.config(
            fg=C_PRI, bg=C_PANEL, activeforeground=C_BG,
            activebackground=C_PRI, font=font_body(9),
            borderwidth=0, highlightthickness=1,
            highlightbackground=C_MID, width=24,
        )
        self._microphone_menu["menu"].config(
            fg=C_PRI, bg=C_PANEL, font=font_body(9),
            activeforeground=C_BG, activebackground=C_PRI,
        )

    def set_microphone_options(self, options, selected_id: str | None):
        self._microphone_options = {label: identifier for identifier, label in options}
        menu = self._microphone_menu["menu"]
        menu.delete(0, "end")
        selected_label = None
        for identifier, label in options:
            menu.add_command(
                label=label,
                command=lambda value=label: self._on_microphone_select(value),
            )
            if identifier == selected_id:
                selected_label = label

        if selected_label is None:
            selected_id = "system-default"
            selected_label = next(
                (
                    label for identifier, label in options
                    if identifier == selected_id
                ),
                "Windows varsayılanı",
            )
        self.selected_microphone_id = selected_id
        self._microphone_var.set(selected_label)

    def _on_microphone_select(self, label: str):
        identifier = self._microphone_options.get(label)
        if identifier is None:
            return
        self.selected_microphone_id = identifier
        if self.on_microphone_change:
            self.on_microphone_change(identifier)

    # ── Mute button ──────────────────────────────────────────────────────────
    def _build_mute_button(self):
        self._mute_canvas = tk.Canvas(self.root, width=110, height=36,
                                       bg=C_BG, highlightthickness=0, cursor="hand2")
        self._mute_canvas.bind("<Button-1>", lambda e: self._toggle_mute())
        self._draw_mute_button()

    def _draw_mute_button(self):
        c = self._mute_canvas
        bw = int(c["width"])
        bh = int(c["height"])
        c.delete("all")
        if self.muted:
            col, icon, lbl = C_MUTED, "MIC", "MUTED"
        else:
            col, icon, lbl = C_GREEN, "MIC", "LIVE"
        bl = 6
        for bx, by, sx, sy in [(0, 0, 1, 1), (bw, 0, -1, 1),
                                (0, bh, 1, -1), (bw, bh, -1, -1)]:
            c.create_line(bx, by, bx+sx*bl, by, fill=col, width=2)
            c.create_line(bx, by, bx, by+sy*bl, fill=col, width=2)
        c.create_text(bw//2, bh//2 - 7, text=icon,
                      fill=col, font=font_body_bold(8))
        c.create_text(bw//2, bh//2 + 7, text=lbl,
                      fill=col, font=font_body_bold(8))
    def _build_pause_button(self):
        self._pause_canvas = tk.Canvas(self.root, width=110, height=36,
                                       bg=C_BG, highlightthickness=0, cursor="hand2")
        self._pause_canvas.bind("<Button-1>", lambda e: self._toggle_pause())
        self._draw_pause_button()

    def _build_save_session_button(self):
        self._save_session_canvas = tk.Canvas(self.root, width=110, height=36,
                                              bg=C_BG, highlightthickness=0, cursor="hand2")
        self._save_session_canvas.bind("<Button-1>", lambda e: self._on_save_session())
        self._draw_save_session_button()

    def _draw_save_session_button(self):
        c = self._save_session_canvas
        bw = int(c["width"])
        bh = int(c["height"])
        c.delete("all")
        col = C_BLUE
        bl = 6
        for bx, by, sx, sy in [(0, 0, 1, 1), (bw, 0, -1, 1),
                                (0, bh, 1, -1), (bw, bh, -1, -1)]:
            c.create_line(bx, by, bx+sx*bl, by, fill=col, width=2)
            c.create_line(bx, by, bx, by+sy*bl, fill=col, width=2)
        c.create_text(bw//2, bh//2 - 7, text="SAVE", fill=col, font=font_body_bold(8))
        c.create_text(bw//2, bh//2 + 7, text="KAYDET", fill=col, font=font_body_bold(8))
    def _build_restore_session_button(self):
        self._restore_session_canvas = tk.Canvas(self.root, width=110, height=36,
                                                bg=C_BG, highlightthickness=0, cursor="hand2")
        self._restore_session_canvas.bind("<Button-1>", lambda e: self._on_restore_session())
        self._draw_restore_session_button()

    def _draw_restore_session_button(self):
        c = self._restore_session_canvas
        bw = int(c["width"])
        bh = int(c["height"])
        c.delete("all")
        col = C_ORG
        bl = 6
        for bx, by, sx, sy in [(0, 0, 1, 1), (bw, 0, -1, 1),
                                (0, bh, 1, -1), (bw, bh, -1, -1)]:
            c.create_line(bx, by, bx+sx*bl, by, fill=col, width=2)
            c.create_line(bx, by, bx, by+sy*bl, fill=col, width=2)
        c.create_text(bw//2, bh//2 - 7, text="BACK", fill=col, font=font_body_bold(8))
        c.create_text(bw//2, bh//2 + 7, text="GERI", fill=col, font=font_body_bold(8))
    def _draw_pause_button(self):
        c = self._pause_canvas
        bw = int(c["width"])
        bh = int(c["height"])
        c.delete("all")
        if self.paused:
            col, top, bottom = C_GOLD, "PLAY", "RESUME"
        else:
            col, top, bottom = C_BLUE, "PAUSE", "DURAKLAT"
        bl = 6
        for bx, by, sx, sy in [(0, 0, 1, 1), (bw, 0, -1, 1),
                               (0, bh, 1, -1), (bw, bh, -1, -1)]:
            c.create_line(bx, by, bx+sx*bl, by, fill=col, width=2)
            c.create_line(bx, by, bx, by+sy*bl, fill=col, width=2)
        c.create_text(bw//2, bh//2 - 7, text=top, fill=col, font=font_body_bold(8))
        c.create_text(bw//2, bh//2 + 7, text=bottom, fill=col, font=font_body_bold(8))
    def _toggle_mute(self):
        self.muted = not self.muted
        self._draw_mute_button()
        if self.muted:
            self.write_log("SYS: Mikrofon kapatıldı.")
        else:
            self.write_log("SYS: Mikrofon açık.")
        self._sync_sound_state()

    def _toggle_pause(self):
        self.paused = not self.paused
        self._draw_pause_button()
        if self.on_pause_toggle:
            self.on_pause_toggle(self.paused)
        else:
            self.set_state("PAUSED" if self.paused else "LISTENING")
        if self.paused:
            self.write_log("SYS: Dex duraklatıldı.")
        else:
            self.write_log("SYS: Dex devam ediyor...")
        self._sync_sound_state()

    def _analyze_screen(self):
        callback = getattr(self, "on_analyze_screen", None)
        if callback and not self._solve_in_progress:
            self._solve_in_progress = True
            def run():
                try:
                    callback()
                finally:
                    self.root.after(0, self._finish_screen_question)
            threading.Thread(target=run, daemon=True).start()

    def _solve_screen_question(self):
        """Use the global minus-key handler to solve the visible question silently."""
        if self._solve_in_progress:
            return
        self.write_log("🔍 Ekran analiz ediliyor...")
        if self.on_solve_question:
            self._solve_in_progress = True

            def solve():
                try:
                    self.on_solve_question()
                finally:
                    self.root.after(0, self._finish_screen_question)

            threading.Thread(target=solve, daemon=True).start()

    def _handle_global_minus(self):
        if self.root.focus_get() is self._input_entry:
            return
        self._solve_screen_question()

    def _handle_global_inline_write(self, window):
        if not self.on_inline_write or not window:
            self.write_log("ERR: Ctrl+, için etkin pencere veya kod servisi hazır değil.")
            return
        if not self._inline_write_lock.acquire(blocking=False):
            self.write_log("SYS: Kod üretimi devam ediyor.")
            return

        def log(message):
            self._global_keyboard_events.put(("log", message))

        def run():
            try:
                replace_command(window, self.on_inline_write, log)
            except Exception as exc:
                log(f"ERR: Ctrl+, işlemi başarısız oldu. {exc}")
            finally:
                self._inline_write_lock.release()

        threading.Thread(target=run, daemon=True, name="DexInlineWriter").start()

    def _finish_screen_question(self):
        self._solve_in_progress = False

    @staticmethod
    def _register_inline_write_hotkeys(user32):
        registered = {}
        for offset, key in enumerate(COMMA_KEYS):
            hotkey_id = INLINE_WRITE_HOTKEY_ID + offset
            if user32.RegisterHotKey(None, hotkey_id, MOD_CONTROL | MOD_NOREPEAT, key):
                registered[hotkey_id] = key
        return registered

    def show_answer_and_move_cursor(self, answer: str):
        self._last_screen_answer = answer
        self.root.after(0, self._show_answer_when_idle, _remove_cursor_target_line(answer))
        if _extract_cursor_target(answer):
            def point():
                message = self._point_at_answer(answer)
                if message:
                    self.write_log(f"SYS: {message}")

            threading.Thread(target=point, daemon=True, name="DexAnswerCursor").start()
        elif isinstance(answer, ScreenAnswer):
            answer.image = None

    def move_cursor_to_screen_answer(self, target_text: str = "") -> str:
        answer = str(target_text or "").strip() or getattr(self, "_last_screen_answer", "")
        if not answer:
            return "Önce ekranda bir soru çözüp cevap bulmam gerekiyor."
        if target_text and not _extract_cursor_target(answer):
            answer = f"CURSOR_TARGET: {target_text}"
        return self._point_at_answer(answer) or "İmleç cevabın üzerine taşındı."

    def _point_at_answer(self, answer):
        try:
            if isinstance(answer, ScreenAnswer):
                hwnd, bounds = answer.hwnd, answer.bounds
                if active_bounds() != (hwnd, bounds):
                    return "Soru penceresi değişti, imleç taşınmadı."
                image = answer.image
                if image is None:
                    hwnd, bounds, image = capture_question()
            else:
                hwnd, bounds, image = capture_question()
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
            if pid.value == os.getpid():
                return "Sorunun bulunduğu pencereyi öne getirin."
            point = self._find_screen_answer_target(answer, image, bounds)
            if not point:
                return "Doğru şıkkın ekrandaki konumu bulunamadı."
            current, region, fresh = capture_question()
            if (current, region) != (hwnd, bounds) or not _answer_region_unchanged(image, fresh, point, bounds):
                return "Soru veya pencere değişti, imleç taşınmadı."
            if not _glide_cursor(point, hwnd, bounds):
                return "Pencere veya imleç konumu değişti, hareket durduruldu."
        except Exception as exc:
            return f"İmleç taşınamadı. {exc}"
        finally:
            if isinstance(answer, ScreenAnswer):
                answer.image = None

    def _find_screen_answer_target(self, answer, image, bounds):
        target = _extract_cursor_target(answer)
        if not target:
            return None
        estimate = getattr(answer, "point", None)
        if pytesseract is None or image is None:
            return None
        left, top, width, height = bounds
        try:
            langs = pytesseract.get_languages(config="")
            language = "+".join(lang for lang in ("tur", "eng") if lang in langs) or None
            for mode in (6, 11):
                data = pytesseract.image_to_data(
                    image, lang=language, config=f"--psm {mode}",
                    output_type=pytesseract.Output.DICT, timeout=5)
                hint = None
                if estimate:
                    hint = ((estimate[0]-left)*image.width/width, (estimate[1]-top)*image.height/height)
                point = _find_ocr_target_bbox(data, target, estimate=hint)
                if point:
                    return (left + point[0]*width/image.width, top + point[1]*height/image.height)
        except Exception as exc:
            self.write_debug(f"OCR hedefi okunamadı. {exc}")
        return None

    def _show_answer_when_idle(self, answer: str):
        if self.is_typing or self.typing_queue:
            self.root.after(50, self._show_answer_when_idle, answer)
            return
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, f"Dex: {answer}\n", "ai")
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")

    def _start_global_keyboard_listener(self):
        """Pynput ile global keyboard listener başlat"""
        print("[Keyboard Listener] Başlatılıyor...")
        self.root.after(50, self._poll_global_keyboard_events)

        def inline_hotkey_thread():
            if os.name != "nt":
                self._global_keyboard_events.put(
                    (
                        "log",
                        "ERR: Ctrl+, global kısayolu yalnızca Windows'ta kullanılabilir.",
                    )
                )
                return
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.restype = wintypes.HWND
            registered = self._register_inline_write_hotkeys(user32)
            for key, label in zip(COMMA_KEYS, ("Ctrl + virgül", "Ctrl + NumPad virgül")):
                if key in registered.values():
                    message = f"SYS: {label} hazır."
                else:
                    message = f"SYS: {label} kaydedilemedi. Başka bir Dex açık olabilir."
                self._global_keyboard_events.put(("log", message))
            if not registered:
                return
            try:
                message = wintypes.MSG()
                while True:
                    result = user32.GetMessageW(
                        ctypes.byref(message), None, 0, 0
                    )
                    if result == 0:
                        break
                    if result == -1:
                        error_code = ctypes.get_last_error()
                        raise OSError(
                            error_code,
                            "Ctrl+, global kısayol dinleyicisi durdu.",
                        )
                    if (
                        message.message == WM_HOTKEY
                        and message.wParam in registered
                    ):
                        self._global_keyboard_events.put(("inline_write", user32.GetForegroundWindow()))
            except Exception as exc:
                self._global_keyboard_events.put(
                    ("log", f"ERR: Ctrl+, kısayol dinleyicisi: {exc}")
                )
            finally:
                for hotkey_id in registered:
                    user32.UnregisterHotKey(None, hotkey_id)

        threading.Thread(
            target=inline_hotkey_thread,
            daemon=True,
            name="DexInlineHotkey",
        ).start()
        
        def on_press(key):
            try:
                key_name = None
                if hasattr(key, 'name'):
                    key_name = str(key.name).lower() if key.name else None
                virtual_key = getattr(key, "vk", None)
                if key_name in {"subtract", "kp_subtract", "kp_minus", "numpad_subtract"} or virtual_key == 0x6D:
                    print(f"[Keyboard Listener] NumPad minus detected (vk={virtual_key})")
                    self._global_keyboard_events.put(("minus", None))
            except Exception as e:
                print(f"[Keyboard Error] {e}")
        
        # Listener thread'ini daemon olarak başlat
        def listener_thread():
            try:
                print("[Keyboard Listener] Pynput listener başlatıldı")
                with keyboard.Listener(on_press=on_press) as listener:
                    listener.join()
            except ImportError:
                print("[ERROR] Pynput yüklü değil. Yükle: pip install pynput")
            except Exception as e:
                print(f"[Keyboard Listener] Kritik hata: {e}")
        
        thread = threading.Thread(target=listener_thread, daemon=True, name="KeyboardListener")
        thread.start()
        print(f"[Keyboard Listener] Thread başlatıldı: {thread.name}")

    def _poll_global_keyboard_events(self):
        while True:
            try:
                event, value = self._global_keyboard_events.get_nowait()
            except queue.Empty:
                break
            try:
                if event == "log":
                    self.write_log(value)
                elif event == "inline_write":
                    self._handle_global_inline_write(value)
                elif event == "minus":
                    self._handle_global_minus()
            except Exception as exc:
                self.write_log(f"ERR: Klavye kısayolu çalıştırılamadı: {exc}")
        self.root.after(50, self._poll_global_keyboard_events)

    def _shutdown(self):
        self.sound.stop_all()
        self.write_log("SYS: Dex kapatılıyor...")
        self.root.after(380, os._exit, 0)

    def _on_bg_button_press(self, event):
        if event.y > HDR_H:
            return None

        if getattr(self,"_maximized",False):
            return "break"
        self._window_interacted = True
        self._begin_manual_drag(event)
        return "break"

    def _begin_manual_drag(self, event):
        self._drag_start_x = event.x_root
        self._drag_start_y = event.y_root
        self._orig_x = self.root.winfo_x()
        self._orig_y = self.root.winfo_y()
        self._drag_event_x = event.x_root
        self._drag_event_y = event.y_root
        self._drag_native_api = None
        self._drag_hwnd = None

        if os.name == "nt" and hasattr(self.root, "tk"):
            try:
                user32 = self._get_windows_drag_api()
                hwnd = self._get_windows_frame_handle()
                cursor = wintypes.POINT()
                rect = wintypes.RECT()
                if not user32.GetCursorPos(ctypes.byref(cursor)):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not user32.GetWindowRect(
                    wintypes.HWND(hwnd), ctypes.byref(rect)
                ):
                    raise ctypes.WinError(ctypes.get_last_error())

                self._drag_native_api = user32
                self._drag_hwnd = hwnd
                self._drag_offset_x = cursor.x - rect.left
                self._drag_offset_y = cursor.y - rect.top
                self._orig_x = rect.left
                self._orig_y = rect.top
            except (AttributeError, OSError, tk.TclError) as exc:
                print(f"[UI] Native drag setup failed; using Tk geometry: {exc}")

        self._drag_target_x = self._orig_x
        self._drag_target_y = self._orig_y
        self._drag_applied_x = self._orig_x
        self._drag_applied_y = self._orig_y
        self._drag_after_id = None
        self._dragging_window = True

    def _on_bg_button_move(self, event):
        if getattr(self, "_dragging_window", False):
            self._drag_event_x = event.x_root
            self._drag_event_y = event.y_root
            if self._drag_native_api is None:
                self._drag_target_x = self._orig_x + (
                    self._drag_event_x - self._drag_start_x
                )
                self._drag_target_y = self._orig_y + (
                    self._drag_event_y - self._drag_start_y
                )
            if self._drag_after_id is None:
                self._drag_after_id = self.root.after(16, self._apply_drag_position)

    def _apply_drag_position(self):
        self._drag_after_id = None
        user32 = self._drag_native_api
        if self._dragging_window and user32 is not None:
            cursor = wintypes.POINT()
            if not user32.GetCursorPos(ctypes.byref(cursor)):
                self._fallback_to_tk_drag(
                    ctypes.WinError(ctypes.get_last_error())
                )
                return
            self._drag_target_x = cursor.x - self._drag_offset_x
            self._drag_target_y = cursor.y - self._drag_offset_y

        if self._dragging_window and (
            self._drag_target_x != self._drag_applied_x
            or self._drag_target_y != self._drag_applied_y
        ):
            if user32 is not None:
                if not user32.SetWindowPos(
                    wintypes.HWND(self._drag_hwnd),
                    None,
                    self._drag_target_x,
                    self._drag_target_y,
                    0,
                    0,
                    0x0001 | 0x0004 | 0x0010,
                ):
                    self._fallback_to_tk_drag(
                        ctypes.WinError(ctypes.get_last_error())
                    )
                    return
            else:
                self.root.geometry(
                    f"+{self._drag_target_x}+{self._drag_target_y}"
                )
            self._drag_applied_x = self._drag_target_x
            self._drag_applied_y = self._drag_target_y

    def _fallback_to_tk_drag(self, error):
        print(f"[UI] Native drag failed; using Tk geometry: {error}")
        self._drag_native_api = None
        self._drag_hwnd = None
        self._orig_x = self._drag_applied_x
        self._orig_y = self._drag_applied_y
        self._drag_start_x = self._drag_event_x
        self._drag_start_y = self._drag_event_y
        self._drag_target_x = self._orig_x
        self._drag_target_y = self._orig_y

    def _on_bg_button_release(self, event):
        was_dragging = self._dragging_window
        if was_dragging:
            if self._drag_after_id is not None:
                self.root.after_cancel(self._drag_after_id)
                self._drag_after_id = None
            self._drag_event_x = getattr(event, "x_root", self._drag_event_x)
            self._drag_event_y = getattr(event, "y_root", self._drag_event_y)
            self._apply_drag_position()
        self._dragging_window = False
        self._draw()

    def _resize_surface(self, width: int, height: int):
        self._set_layout_metrics(width, height)
        self.bg.configure(width=self.W, height=self.H)
        self.bg.place(x=0, y=0)
        self._place_layout_widgets()
        if hasattr(self, "_social_bar"):
            self._social_bar.place(x=14, y=self.H - FOOTER_H - 52)

    # ── Input bar ────────────────────────────────────────────────────────────
    def _build_input_bar(self, lw: int):
        x0 = self.CHAT_X
        btn_w = 76
        gap = 8
        inp_w = lw - btn_w - gap

        self._input_var   = tk.StringVar()
        self._input_entry = tk.Entry(
            self.root, textvariable=self._input_var,
            fg=C_TEXT, bg="#041212", insertbackground=C_TEXT,
            borderwidth=0, font=font_body(11),
            highlightthickness=1, highlightbackground=C_DIM,
            highlightcolor=C_PRI)
        self._input_submit_job = None
        self._last_input_minus_time = 0.0
        self._input_entry.place(
            x=x0, y=self.CHAT_INPUT_Y, width=inp_w, height=INPUT_H)
        self._input_entry.bind("<Return>", self._on_input_enter)
        self._input_entry.bind("<KP_Enter>", self._on_input_enter)
        self._input_entry.bind("<KeyPress-minus>", self._on_input_minus)
        self._input_entry.bind("<KeyPress-KP_Subtract>", self._on_input_minus)

        self._send_btn = tk.Button(
            self.root, text="SEND ▸",
            command=self._on_input_submit,
            fg=C_ORG, bg=C_PANEL,
            activeforeground=C_BG, activebackground=C_ORG,
            font=font_body_bold(10),
            borderwidth=0, cursor="hand2",
            highlightthickness=1, highlightbackground=C_ORG)
        self._send_btn.place(
            x=x0+inp_w+gap, y=self.CHAT_INPUT_Y,
            width=btn_w, height=INPUT_H)

    def _place_layout_widgets(self):
        self.log_frame.place(x=self.CHAT_X, y=self.CHAT_Y, width=self.CHAT_W, height=self.CHAT_H)
        gap = 14
        mute_w = 110
        pause_w = 110
        shutdown_w = 130
        save_w = 110
        restore_w = 110
        total = mute_w + pause_w + shutdown_w + save_w + restore_w + gap * 4
        start_x = self.FCX - total // 2
        row1_y = self.CTRL_Y + 20

        self._mute_canvas.place(x=start_x, y=row1_y)
        self._pause_canvas.place(x=start_x + mute_w + gap, y=row1_y)
        self._shutdown_canvas.place(x=start_x + mute_w + pause_w + gap * 2, y=row1_y)
        self._save_session_canvas.place(x=start_x + mute_w + pause_w + shutdown_w + gap * 3, y=row1_y)
        self._restore_session_canvas.place(x=start_x + mute_w + pause_w + shutdown_w + save_w + gap * 4, y=row1_y)

        # Minimize button - sağ üst köşe (durum indikatörüne göre)
        for i,(button,_) in enumerate(self._window_controls):
            button.place(x=self.W-146+i*46,y=18)

        geo = self._settings_geometry
        if self._settings_open:
            self._settings_panel.place(x=geo["panel_x"],y=geo["panel_y"],
                width=geo["panel_w"],height=geo["panel_h"])
            self._settings_panel.lift()
            if self.setup_frame is not None:
                self.setup_frame.lift()
        else:
            self._settings_panel.place_forget()

        inp_w = self.CHAT_W - 84
        self._input_entry.place(x=self.CHAT_X, y=self.CHAT_INPUT_Y, width=inp_w, height=INPUT_H)
        self._send_btn.place(x=self.CHAT_X + inp_w + 8, y=self.CHAT_INPUT_Y, width=76, height=INPUT_H)

    def _submit_pending_input(self):
        self._input_submit_job = None
        self._on_input_submit()

    def _on_input_enter(self, event=None):
        now = time.monotonic()
        if self._input_submit_job is not None:
            self.root.after_cancel(self._input_submit_job)
            self._input_submit_job = None
        elif now - self._last_input_minus_time <= INPUT_SHORTCUT_WINDOW_MS / 1000:
            cursor = self._input_entry.index(tk.INSERT)
            value = self._input_entry.get()
            if cursor > 0 and value[cursor - 1:cursor] == "-":
                self._input_entry.delete(cursor - 1, cursor)
            self._last_input_minus_time = 0.0
            self._on_input_submit()
            return "break"

        self._input_submit_job = self.root.after(
            INPUT_SHORTCUT_WINDOW_MS, self._submit_pending_input)
        return "break"

    def _on_input_minus(self, event=None):
        if self._input_submit_job is not None:
            self.root.after_cancel(self._input_submit_job)
            self._input_submit_job = None
            self._last_input_minus_time = 0.0
            self._on_input_submit()
            return "break"
        self._last_input_minus_time = time.monotonic()

    def _on_input_submit(self, event=None):
        if self._input_submit_job is not None:
            self.root.after_cancel(self._input_submit_job)
            self._input_submit_job = None
        self._last_input_minus_time = 0.0
        text = self._input_var.get().strip()
        if not text:
            return
        if self.paused and not is_dex_shutdown(text):
            self.write_log("SYS: Dex duraklatılmış durumda. Devam etmek için pause'u kapat.")
            return
        self._input_var.set("")
        if text.lower() in ("sus", "dur", "stop", "sessiz", "kes"):
            self.write_log("SYS: ⏹ Ses kesildi.")
            if self.on_stop_command:
                threading.Thread(target=self.on_stop_command, daemon=True).start()
            return
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(text,), daemon=True).start()

    # ── State & callbacks ────────────────────────────────────────────────────
    def set_state(self, state: str):
        if threading.get_ident() != getattr(self, "_ui_thread_id", threading.main_thread().ident):
            self.root.after(0, self.set_state, state)
            return
        previous = getattr(self, "_dex_state", "")
        self._dex_state = state
        self.speaking = (state == "SPEAKING")
        if state == "THINKING":
            self.sound.start_thinking()
        elif previous == "THINKING":
            self.sound.stop_thinking()
        if state == "ERROR" and previous != "ERROR":
            self.sound.play_error()

    def set_user_speaking(self, value: bool):
        self.mark_user_activity(value)

    def mark_user_activity(self, active: bool = True):
        self.user_speaking = active
        self._user_speaking_until = time.time() + (0.9 if active else 0.0)

    def get_effects_volume(self) -> float:
        return self.sound.get_volume()

    def effects_enabled(self) -> bool:
        return bool(self._effects_active)

    def play_success_sfx(self):
        self.root.after(0, self.sound.play_success)

    def play_error_sfx(self):
        self.root.after(0, self.sound.play_error)

    def show_prayer_notification(self, prayer_name: str, remaining_minutes: int):
        self.write_log(f"SYS: {prayer_name} namazı vaktinin çıkmasına {remaining_minutes} dakika kaldı.")

        def glow():
            try:
                from actions.edge_glow import show_glow
                show_glow()
            except Exception as exc:
                self.write_debug(f"Namaz uyarısı gösterilemedi. {exc}")

        threading.Thread(target=glow, name="DexPrayerGlow", daemon=True).start()

    def play_notification_sound(self):
        """Bildirim sesini çal"""
        try:
            self.sound.play_notification()
        except:
            pass

    def wake_up(self):
        """Çift alkışla tetiklenir — pencereyi öne getirir."""
        def _do():
            if self.root.state() == "iconic":
                self.root.deiconify()
        self.root.after(0, _do)

    def focus_panel(self, section: str, duration_ms: int = 4200):
        section = (section or "").strip().lower()
        if not section:
            return

        def _apply():
            self._panel_focus = section
            self._panel_focus_until = time.time() + max(0.8, duration_ms / 1000.0)

        self.root.after(0, _apply)

    def _state_color(self, state: str | None = None) -> str:
        effective = state or self._dex_state
        if effective == "PAUSED":
            return C_MID
        return STATE_HEX_COLORS.get(effective, C_PRI)

    def _state_badge_text(self, state: str) -> str:
        if state == "INITIALISING":
            return "CONNECTING"
        if state == "ERROR":
            return "ERROR"
        if state == "PAUSED":
            return "DURAKLATILDI"
        return "ÇEVRİMİÇİ" if self.online and not self.local_only else "YEREL"

    # ── Log ──────────────────────────────────────────────────────────────────
    def write_log(self, text: str):
        if threading.get_ident() != getattr(self, "_ui_thread_id", threading.main_thread().ident):
            self.root.after(0, self.write_log, text)
            return
        self.typing_queue.append(text)
        tl = text.lower()
        if tl.startswith("siz:") or tl.startswith("you:"):
            self.mark_user_activity(True)
            self.set_state("THINKING")
        elif tl.startswith(("err:", "error:")):
            self.set_state("ERROR")
            self.write_debug(text, level="ERROR")
        if not self.is_typing:
            self._start_typing()

    def _start_typing(self):
        if not self.typing_queue:
            self.is_typing = False
            return
        self.is_typing = True
        text = self.typing_queue.popleft()
        tl   = text.lower()
        if   tl.startswith("siz:") or tl.startswith("you:"):   tag = "you"
        elif tl.startswith("dex:") or tl.startswith("ai:"): tag = "ai"
        elif tl.startswith(("err:", "error:")):           tag = "err"
        else:                                                    tag = "sys"
        self.log_text.configure(state="normal")
        self._type_char(text, 0, tag)

    def _type_char(self, text, i, tag):
        if i < len(text):
            self.log_text.insert(tk.END, text[i], tag)
            self.log_text.see(tk.END)
            self.root.after(7, self._type_char, text, i+1, tag)
        else:
            self.log_text.insert(tk.END, "\n")
            self.log_text.configure(state="disabled")
            self.root.after(20, self._start_typing)

    # ── Stats ────────────────────────────────────────────────────────────────
    def _update_stats(self):
        try:
            self._stats['cpu']  = psutil.cpu_percent()
            self._stats['ram']  = psutil.virtual_memory().percent
            self._stats['disk'] = psutil.disk_usage('C:\\').percent
            batt = psutil.sensors_battery()
            self._stats['battery'] = batt.percent if batt else 100.0
            now = time.time()
            net = psutil.net_io_counters()
            dt  = now - self._last_net_t
            if dt > 0:
                self._stats['net_up']   = max(0, (net.bytes_sent - self._last_net.bytes_sent) / dt / 1024)
                self._stats['net_down'] = max(0, (net.bytes_recv - self._last_net.bytes_recv) / dt / 1024)
            self._last_net   = net
            self._last_net_t = now
            self._cpu_hist.pop(0)
            self._cpu_hist.append(self._stats['cpu'])
        except Exception:
            pass

    # ── Animation loop ───────────────────────────────────────────────────────
    def _animate(self):
        if self._dragging_window:
            self.root.after(100, self._animate)
            return

        self.tick += 1
        t   = self.tick
        now = time.time()

        if self.user_speaking and now > self._user_speaking_until:
            self.user_speaking = False

        if t % 90 == 0:
            threading.Thread(target=self._update_stats, daemon=True).start()
        if t % 30 == 1 and (time.time() >= self._brief_due or self._brief_day != datetime.now().date()):
            self._kick_brief_refresh()

        if t % 38 == 0:
            self.status_blink = not self.status_blink

        self._draw()
        self.root.after(33, self._animate)

    # ── Yardımcı ─────────────────────────────────────────────────────────────
    @staticmethod
    def _ac(r, g, b, a):
        f = max(0, min(255, int(a))) / 255.0
        return f"#{int(r*f):02x}{int(g*f):02x}{int(b*f):02x}"

    @staticmethod
    def _split_summary_lines(text: str, limit: int = 4) -> list[str]:
        raw = (text or "").strip()
        if not raw:
            return []
        raw = raw.replace(" ve ", ", ")
        parts = [part.strip(" .") for part in raw.split(",") if part.strip()]
        return parts[:limit]

    def _show_location_status(self):
        if not hasattr(self,"_place_label"):
            return
        if self.local_only:
            self._place_label.configure(text="Yerel mod")
            self._place_detail.configure(text="Yenilemek için otomatik moda geç.")
            return
        place = getattr(self,"_brief_place",None)
        self._place_label.configure(text="Konum aranıyor…" if getattr(self,"_brief_refresh_busy",False) else
                                    place.label if place else "Konum bulunamadı")
        station = getattr(self,"_prayer_data",{}).get("station","Bekleniyor")
        self._place_detail.configure(text=(place.source+"\nDiyanet takvimi · "+station) if place else "Windows konum hizmetini kontrol et.")

    def _kick_brief_refresh(self,force=False):
        if self.local_only or self._brief_refresh_busy:
            return
        self._brief_refresh_busy = True
        if force:
            self._show_location_status()
        threading.Thread(target=self._refresh_brief_cards,args=(force,),daemon=True).start()

    def _refresh_brief_cards(self,force=False):
        day = datetime.now().date()
        delay = 60
        try:
            place = current_place(force_refresh=force)
            self._brief_place = place
            if self.local_only:
                return
            try:
                self._weather_card = weather_card(place)
            except Exception:
                self._weather_card = {"error":"Hava verisi alınamadı"}
            if self.local_only:
                return
            data = get_prayer_times(day,place)
            self._prayer_data = dict(data,day=day)
            if "error" not in self._weather_card and "error" not in data:
                delay = 300 if place.source.startswith("Windows") else 60
        except Exception:
            self._brief_place = None
            self._weather_card = {"error":"Konum alınamadı"}
            self._prayer_data = {"error":"Konum alınamadı","day":day}
        finally:
            self._brief_day = day
            self._brief_due = time.time()+delay
            self._brief_refresh_busy = False
            self.root.after(0,self._show_location_status)

    def _draw_daily(self,c,section,x,y,width,height,accent,fg):
        now = datetime.now()
        right = x+width
        top = y+32
        h = height-36
        soft = "#92b9bc"
        def label(left,mid,value,size,color=fg,end=False,bold=False,limit=None):
            size = int(min(size,(limit or width)/max(1,len(value)) * 1.65))
            c.create_text(left,mid,text=value,anchor="e" if end else "w",fill=color,
                          font=("Segoe UI",-max(9,size),"bold" if bold else "normal"))
        if section=="time":
            weekday = ("Pazartesi","Salı","Çarşamba","Perşembe","Cuma","Cumartesi","Pazar")[now.weekday()]
            label(right,y+13,weekday,14,accent,True,True)
            mid = top+h*.36
            label(x,mid,f"{now:%H:%M}",min(h*.60,width*.24),fg,bold=True)
            radius = min(h*.21,width*.10)
            cx = right-radius-2
            bounds = (cx-radius,mid-radius,cx+radius,mid+radius)
            c.create_oval(*bounds,outline="#193533",width=2)
            c.create_arc(*bounds,start=90,extent=-now.second*6,style="arc",outline=accent,width=2)
            c.create_text(cx,mid,text=f"{now:%S}",fill=accent,font=("Segoe UI",-int(radius),"bold"))
            label(x,top+h*.83,f"{now.day} {MONTHS[now.month-1]} {now.year}",min(17,h*.24),soft)
            return
        if self.local_only:
            label(x,top+h*.5,"Yerel mod · Güncelleme kapalı",14,soft)
            return
        if section=="weather":
            w = self._weather_card
            if "stamp" not in w or abs((now-w["stamp"]).total_seconds())>3600:
                label(x,top+h*.5,w.get("error","Veri bekleniyor…"),14,soft)
                return
            label(right,y+13,f"{w['stamp']:%H:%M}",14,soft,True)
            label(x,top+h*.12,w["place"],min(h*.16,16),fg,bold=True)
            label(x,top+h*.44,w["temp"],min(h*.35,width*.15),accent,bold=True)
            label(right,top+h*.44,w["condition"],min(17,h*.17),fg,True,True,width*.56)
            label(x,top+h*.71,"Hissedilen "+w["feel"],min(15,h*.15),soft)
            label(right,top+h*.71,"Nem "+w["humidity"],min(15,h*.15),soft,True)
            label(x,top+h*.91,w["source"]+"   ·   Open-Meteo",min(13,h*.14),soft)
            return
        data = self._prayer_data
        if data.get("day")!=now.date() or "error" in data:
            label(x,top+h*.5,data.get("error","Vakitler yükleniyor…"),14,soft)
            return
        clock = now.strftime("%H:%M")
        active,upcoming,delta = prayer_progress(data,now)
        row = h/7
        label(x,top+row*.5,("Kayıtlı · " if data.get("saved") else "Diyanet · ")+data["station"],min(14,row*.67),soft,limit=width*.53)
        next_name = "Sabah" if upcoming=="imsak" else NAMES[upcoming]
        label(right,top+row*.5,"Sıradaki · "+next_name,min(13,row*.6),accent,True,limit=width*.45)
        for i,(key,name) in enumerate(NAMES.items(),1):
            start = top+i*row
            mid = start+row*.5
            selected = key==active
            if selected or i%2:
                c.create_rectangle(x-5,start,right+5,start+row,fill="#0c473b" if selected else "#081a1a",outline="")
            if selected:
                c.create_rectangle(x-5,start,x-2,start+row,fill=accent,outline="")
                if delta is not None:
                    hours,minutes = divmod(delta,60)
                    left = (f"{hours} sa " if hours else "")+f"{minutes} dk"
                    if width>=265:
                        left += " kaldı"
                    label(x+width*.28,mid,left,min(row*.55,14),accent,bold=True,limit=width*.46)
            color = accent if selected else fg if data[key]>clock else soft
            label(x+4,mid,name,min(16,row*.68),color,bold=selected)
            label(right-3,mid,data[key],min(17,row*.72),color,True,True)

    def _bar(self, c, x, y, w, h, pct, color):
        c.create_rectangle(x, y, x+w, y+h, fill="#061212", outline=C_DIM, width=1)
        fw = max(1, int(w * pct / 100))
        c.create_rectangle(x+1, y+1, x+fw, y+h-1, fill=color, outline="")

    def _sparkline(self, c, x, y, w, h, data):
        c.create_rectangle(x, y, x+w, y+h, fill="#050e0e", outline=C_DIM, width=1)
        n = len(data)
        if n < 2:
            return
        step = (w - 2) / (n - 1)
        h2   = h - 2
        coords = []
        for i, v in enumerate(data):
            coords.append(x + 1 + i * step)
            coords.append(y + h - 1 - int(h2 * v / 100))
        c.create_line(*coords, fill=C_PRI, width=1, smooth=True)

    def _bracket(self, c, x0, y0, pw, ph, col=None, bl=12):
        col = col or C_PRI
        for bx, by, sx, sy in [(x0, y0, 1, 1), (x0+pw, y0, -1, 1),
                                (x0, y0+ph, 1, -1), (x0+pw, y0+ph, -1, -1)]:
            c.create_line(bx, by, bx+sx*bl, by, fill=col, width=2)
            c.create_line(bx, by, bx, by+sy*bl, fill=col, width=2)

    def _draw_info_card(self, c, x0, y0, pw, ph, title, accent=C_PRI):
        focus = max(0.0, min(1.0, getattr(self, "_card_focus_boost", 0.0)))
        dimmed = bool(getattr(self, "_card_dimmed", False))
        glow = int(55 + 120 * focus)
        border = accent if focus > 0.08 else ("#35504d" if dimmed else self._ac(0, 120, 112, 190))
        fill = "#071111" if dimmed else "#030d0d"
        c.create_rectangle(x0, y0, x0+pw, y0+ph, fill=fill, outline="")
        if focus > 0.08:
            for inset in range(3):
                c.create_rectangle(
                    x0-inset, y0-inset, x0+pw+inset, y0+ph+inset,
                    outline=self._ac(*ORB_COLORS["LISTENING"], max(12, glow - inset * 28)),
                    width=1,
                )
        self._bracket(c, x0, y0, pw, ph, col=border, bl=10)
        title_fill = "#6f7d7b" if dimmed else accent
        line_fill = "#173130" if dimmed else C_DIM
        # Başlık daha iyi pozisyonlanıyor - sol panelde
        c.create_text(x0+14, y0+12, text=title, fill=title_fill,
                      font=font_display(10), anchor="w")
        # Ayırıcı çizgi daha aşağıda - yazı ve içerik arasında boşluk
        c.create_line(x0+12, y0+30, x0+pw-12, y0+30, fill=line_fill)

    def _focus_boost_for(self, section: str) -> float:
        if self._panel_focus != section:
            return 0.0
        remaining = self._panel_focus_until - time.time()
        if remaining <= 0:
            return 0.0
        pulse = 0.65 + 0.35 * math.sin(self.tick * 0.12)
        return min(1.0, remaining / 4.0) * pulse

    # ── Health overlay (sol panel) ────────────────────────────────────────────
    def show_health_hologram(self, query: str, data_str: str):
        def _show():
            self._health_visible = True
            self._health_query   = query.lower()
            self._health_display = data_str
            self._panel_focus = "health"
            self._panel_focus_until = time.time() + 5.0
            if self._health_hide_job:
                self.root.after_cancel(self._health_hide_job)
            self._health_hide_job = self.root.after(14000, self._hide_health_hologram)
        self.root.after(0, _show)

    def _hide_health_hologram(self):
        self._health_visible  = False
        self._health_hide_job = None

    def _draw_health_overlay(self, c):
        x0, y0 = 4, HDR_H + 4
        pw = self.LEFT_W - 8
        ph = self.H - HDR_H - FOOTER_H - 90
        pulse = 0.5 + 0.5 * math.sin(self.tick * 0.08)

        c.create_rectangle(x0, y0, x0+pw, y0+ph,
                           fill="#011510", outline=C_PRI, width=1)
        self._bracket(c, x0, y0, pw, ph, col=C_ORG, bl=10)

        title_col = self._ac(0, 212, 192, int(200 + 55*pulse))
        c.create_text(x0+pw//2, y0+18, text="◈ HEALTH ◈",
                      fill=title_col, font=font_display(11))
        c.create_line(x0+8, y0+30, x0+pw-8, y0+30, fill=C_MID)

        lines = [l for l in self._health_display.split('\n') if l.strip()]
        ly = y0 + 44
        for line in lines:
            if ly > y0 + ph - 14:
                break
            if line.startswith("──"):
                c.create_line(x0+8, ly, x0+pw-8, ly, fill=C_DIM)
                ly += 10
            elif ":" in line:
                parts = line.split(":", 1)
                lbl   = parts[0].strip()
                val   = parts[1].strip() if len(parts) > 1 else ""
                c.create_text(x0+10, ly, text=lbl+":", fill=C_MID,
                              font=font_body(10), anchor="w")
                c.create_text(x0+pw-10, ly, text=val, fill=C_ORG,
                              font=font_body_bold(10), anchor="e")
                ly += 20
            else:
                c.create_text(x0+10, ly, text=line, fill=C_TEXT,
                              font=font_body(9), anchor="w")
                ly += 17

    # ── Sol panel ─────────────────────────────────────────────────────────────
    def _draw_left_panel(self, c):
        if self._health_visible:
            self._draw_health_overlay(c)
            return

        x0 = 10
        y0 = HDR_H + 10
        pw = self.LEFT_W - 18
        gap = 14
        total_h = self.H - HDR_H - FOOTER_H - 20
        card_area_h = total_h - gap * 3
        pad = 14
        bw = pw - 2 * pad

        cards = [
            ("time", .16, "SAAT", C_GOLD),
            ("weather", .23, "HAVA DURUMU", "#65caff"),
            ("prayers", .33, "NAMAZ VAKİTLERİ", C_GREEN),
            ("system", .28, "SİSTEM", C_PRI),
        ]
        any_focus_active = bool(self._panel_focus) and (self._panel_focus_until > time.time())
        weights = []
        for section, weight, _, _ in cards:
            weights.append(weight + (0.12 if self._focus_boost_for(section) > 0.08 else 0.0))
        total_weight = sum(weights)
        heights = [int(card_area_h * (weight / total_weight)) for weight in weights]
        heights[-1] += card_area_h - sum(heights)

        current_y = y0
        for (section, _, title, accent), ph in zip(cards, heights):
            focus_boost = self._focus_boost_for(section)
            dimmed = any_focus_active and focus_boost <= 0.08
            shift_x = int(14 * focus_boost)
            extra_w = int(22 * focus_boost)
            section_x = x0 + shift_x
            section_pw = pw + extra_w
            section_pad = pad + int(2 * focus_boost)
            section_bw = section_pw - 2 * section_pad
            muted_label = "#647270" if dimmed else C_MID
            muted_text = "#7e8a88" if dimmed else C_TEXT
            muted_primary = "#8ea19d" if dimmed else C_PRI
            muted_blue = "#829594" if dimmed else C_BLUE
            muted_green = "#85a393" if dimmed else C_GREEN
            muted_gold = "#a1997e" if dimmed else C_GOLD
            muted_warn = "#8d7f77" if dimmed else C_ORG2
            muted_red = "#8a7779" if dimmed else C_RED
            self._card_focus_boost = focus_boost
            self._card_dimmed = dimmed
            self._draw_info_card(c, section_x, current_y, section_pw, ph, title, accent=accent if not dimmed else "#72807f")

            if section != "system":
                self._draw_daily(c,section,section_x+section_pad,current_y,section_bw,ph,
                                 accent if not dimmed else muted_primary,muted_text)
            elif section == "system":
                cy = current_y + 38
                uptime = int(time.time() - self._started_at)
                up_min, up_sec = divmod(uptime, 60)
                up_hr, up_min = divmod(up_min, 60)
                c.create_text(section_x+section_pad, cy, text=f"UPTIME  {up_hr:02d}:{up_min:02d}:{up_sec:02d}",
                              fill=muted_label, font=font_body_bold(9), anchor="w")
                cy += 22
                for label, key, unit in [("CPU", "cpu", "%"), ("RAM", "ram", "%"), ("DISK", "disk", "%"), ("BATTERY", "battery", "%")]:
                    val = self._stats[key]
                    col = C_RED if val > 80 and key != "battery" else C_ORG if val > 55 and key != "battery" else (C_RED if key == "battery" and val < 20 else C_GREEN if key == "battery" else C_PRI)
                    if dimmed:
                        col = muted_red if col == C_RED else muted_warn if col == C_ORG else muted_green if col == C_GREEN else muted_primary
                    c.create_text(section_x+section_pad, cy, text=label, fill=muted_label, font=font_body(10), anchor="w")
                    c.create_text(section_x+section_pw-section_pad, cy, text=f"{val:.0f}{unit}", fill=col, font=font_body_bold(10), anchor="e")
                    cy += 14
                    self._bar(c, section_x+section_pad, cy, section_bw, 7, val, col)
                    cy += 16
                up = self._stats["net_up"]
                down = self._stats["net_down"]
                up_s = f"{up:.1f} KB/s" if up < 1000 else f"{up/1024:.1f} MB/s"
                down_s = f"{down:.1f} KB/s" if down < 1000 else f"{down/1024:.1f} MB/s"
                c.create_line(section_x+section_pad, cy-4, section_x+section_pw-section_pad, cy-4, fill="#173130" if dimmed else C_DIM)
                c.create_text(section_x+section_pad, cy+10, text=f"▲ {up_s}", fill=muted_warn, font=font_body(10), anchor="w")
                c.create_text(section_x+section_pw-section_pad, cy+10, text=f"▼ {down_s}", fill=muted_green, font=font_body(10), anchor="e")

            current_y += ph + gap

        self._card_focus_boost = 0.0
        self._card_dimmed = False

    # ── Sağ panel ─────────────────────────────────────────────────────────────
    def _draw_right_panel(self, c):
        x0  = self.CHAT_PANEL_X
        y0  = self.CHAT_PANEL_Y
        pw  = self.CHAT_PANEL_W
        ph  = self.CHAT_PANEL_H
        pad = 10

        c.create_rectangle(x0, y0, x0+pw, y0+ph, fill="#030d0d", outline="")
        self._bracket(c, x0, y0, pw, ph, col=C_MID)

        if self.paused:
            sc, st = C_MID, "PAUSED"
        else:
            sc, st = self._state_color(self._dex_state), self._dex_state

        # Başlık yazıları - daha geniş boşluk ile (y0+18 → y0+14 ve başlık alanı artırıldı)
        c.create_text(x0+pad+4, y0+14, text="CONVERSATION", fill=C_PRI,
                      font=font_display(11), anchor="w")
        c.create_text(x0+pw-pad-4, y0+14, text=st, fill=sc,
                      font=font_body_bold(10), anchor="e")
        
        # Ayırıcı çizgi - yazıların altında (daha aşağıda)
        c.create_line(x0+pad, y0+32, x0+pw-pad, y0+32, fill=C_DIM)

    # ── Minimal personal-assistant display ───────────────────────────────────
    def _draw_assistant_core(self, c):
        state = "PAUSED" if self.paused else self._dex_state
        accent = self._state_color(state)
        center_x = self.FCX
        center_y = self.FCY
        radius = max(64, min(122, int(self.FACE * 0.26)))
        outer = radius + 16
        start_angle = (self.tick * 2) % 360

        c.create_oval(
            center_x - outer, center_y - outer,
            center_x + outer, center_y + outer,
            outline=C_DIM, width=1,
        )
        c.create_arc(
            center_x - outer, center_y - outer,
            center_x + outer, center_y + outer,
            start=start_angle, extent=286, style=tk.ARC,
            outline=accent, width=3,
        )
        c.create_oval(
            center_x - radius, center_y - radius,
            center_x + radius, center_y + radius,
            fill="#030f0f", outline=C_MID, width=2,
        )
        c.create_oval(
            center_x - radius + 12, center_y - radius + 12,
            center_x + radius - 12, center_y + radius - 12,
            fill="#041515", outline=C_DIM, width=1,
        )
        c.create_text(
            center_x, center_y - 12,
            text="D",
            fill=accent,
            font=font_display(max(48, int(radius * 0.76))),
        )
        c.create_text(
            center_x, center_y + radius + 28,
            text="DEX  ·  PERSONAL AI",
            fill=C_TEXT,
            font=font_body_bold(10),
        )
        c.create_text(
            center_x, center_y + radius + 46,
            text="PC CONTROL",
            fill=C_MID,
            font=font_body(8),
        )

    # ── Ana çizim ─────────────────────────────────────────────────────────────
    def _draw(self):
        c  = self.bg
        W  = self.W
        H  = self.H
        c.delete("all")

        # ── Bölücü çizgiler (ince, soluk) ────────────────────────────────────
        c.create_line(self.LEFT_W, HDR_H, self.LEFT_W, H-FOOTER_H,
                      fill=C_DIM, width=1)
        c.create_line(W-self.RIGHT_W, HDR_H, W-self.RIGHT_W, H-FOOTER_H,
                      fill=C_DIM, width=1)

        # ── Yan paneller ──────────────────────────────────────────────────────
        self._draw_left_panel(c)
        self._draw_right_panel(c)

        # ── Assistant graphic ────────────────────────────────────────────────
        self._draw_assistant_core(c)

        state_label = "PAUSED" if self.paused else self._dex_state
        state_col = self._state_color(state_label)
        c.create_text(self.FCX, self.CTRL_Y - 34, text=SYSTEM_NAME,
                      fill=C_TEXT, font=font_display(18))
        if state_label == "LISTENING" and not self.muted:
            peak = self.microphone_peak
            label = "Dinliyorum · " + ("Sinyal yok" if peak <= 2 else f"Mikrofon {min(100, round(100*(peak/32768)**0.5))}%")
        else:
            label = state_label.title()
        c.create_text(self.FCX, self.CTRL_Y - 12, text=f"● {label}",
                      fill=state_col, font=font_body_bold(11))

        # ── HEADER ───────────────────────────────────────────────────────────
        c.create_rectangle(0, 0, W, HDR_H, fill="#010a0a", outline="")
        # Alt çizgi — teal parlak
        c.create_line(0, HDR_H, W, HDR_H, fill=C_MID, width=1)
        for i in range(3):
            a = 60 - i * 18
            c.create_line(0, HDR_H-1-i, W, HDR_H-1-i,
                          fill=self._ac(0, 180, 165, a), width=1)

        # Büyük başlık
        c.create_text(W//2, 24, text=SYSTEM_NAME,
                      fill=C_PRI, font=font_display(26))
        c.create_text(W//2, 52, text="Digital Executive Xsystem",
                      fill=C_MID, font=font_body(11))

        # Sol: model badge
        c.create_text(22, 36, text=self._mode_badge(),
                      fill=C_DIM, font=font_body(10), anchor="w")

        # Sağ: durum indikatörü
        indicator_state = "PAUSED" if self.paused else self._dex_state
        ind_col = self._state_color(indicator_state)
        indicator_text = self._state_badge_text(indicator_state)
        sym = "●" if self.status_blink else "○"
        c.create_text(W-162, 36, text=f"{sym}  {indicator_text}",
                      fill=ind_col, font=font_body_bold(11), anchor="e")

        # ── FOOTER ───────────────────────────────────────────────────────────
        c.create_rectangle(0, H-FOOTER_H, W, H, fill="#010a0a", outline="")
        c.create_line(0, H-FOOTER_H, W, H-FOOTER_H, fill=C_DIM, width=1)
        c.create_text(W//2, H-13, fill=C_DIM, font=font_body(9),
                      text="Dex · Windows Edition · Realtime Voice Core")
        c.create_text(W-18, H-13, fill=C_DIM, font=font_body(9),
                      text="[Ctrl+,] KOD  [F4] MİK  [F5] DURAKLAT  [F6] MOD  [F7] SES  [F8] TELEFON", anchor="e")

    def _mode_badge(self):
        if self.local_only:
            return "YEREL · F6 Otomatik"
        return "ÇEVRİMİÇİ · F6 Yerel" if self.online else "YEREL · Otomatik"

    def _toggle_mode(self):
        self._brief_due = 0
        self.local_only = not self.local_only
        self._draw_settings_button()
        if self.on_mode_change:
            self.on_mode_change()
        self.write_log("SYS: " + ("Yerel mod seçildi." if self.local_only else "Otomatik bağlantı açık."))
        try:
            save_app_config({"local_only": self.local_only})
        except OSError as exc:
            self.write_log(f"ERR: Mod tercihi kaydedilemedi. {exc}")

    def set_online(self, online):
        self.online = online
        self.root.after(0, self._draw_settings_button)
        if online:
            self.write_log("SYS: Gemini Live bağlı. Sesli sohbet açık.")
            self._kick_brief_refresh()
        else:
            self.write_log("SYS: Yerel mod etkin. Türkçe sohbet ve bilgisayar komutları açık.")

    def _escape_settings(self,event=None):
        if self.setup_frame is not None:
            self._close_setup_ui()
        elif self._settings_open:
            self._toggle_settings_panel()
        else:
            self._shutdown()
        return "break"

    def _show_setup_ui(self):
        self._close_setup_ui()
        panel = self.setup_frame = tk.Frame(self.root,bg="#081719",highlightbackground="#32756e",highlightthickness=1)
        panel.place(relx=.5,rely=.5,anchor="center",width=min(self.W-32,496),height=446)
        panel.lift()
        self._pref_label(panel,"API ayarları",22,"#e5f7f6",True).place(x=23,y=18)
        self._pref_label(panel,"Gemini anahtarı çevrimiçi sohbet için kullanılır. Yerel modda bu alanı boş bırakabilirsin.",
                         14,wrap=424).place(x=23,y=58)
        cfg = load_app_config()
        for index,(attr,key,name) in enumerate((
                ("api_entry","gemini_api_key","Gemini API anahtarı"),
                ("youtube_api_entry","youtube_api_key","YouTube API anahtarı"),
                ("youtube_handle_entry","youtube_channel_handle","YouTube kanal adı veya @kullanıcıadı"))):
            y = 119+index*81
            self._pref_label(panel,name,14,"#c6dede",True).place(x=23,y=y)
            entry = tk.Entry(panel,fg="#e5f7f6",bg="#123034",insertbackground="#62ebca",
                             bd=0,highlightthickness=1,highlightbackground="#245054",highlightcolor="#62ebca",
                             font=("Segoe UI",-15),show="•" if index<2 else "")
            entry.place(x=23,y=y+27,relwidth=1,width=-46,height=37)
            entry.insert(0,str(cfg.get(key) or ""))
            setattr(self,attr,entry)
        self._pref_button(panel,"Vazgeç",self._close_setup_ui).place(x=23,y=382,width=126,height=40)
        self._pref_button(panel,"Değişiklikleri kaydet",self._save_api_key,True).place(relx=1,x=-220,y=382,width=197,height=40)
        self.api_entry.focus_set()

    def _save_api_key(self):
        key = self.api_entry.get().strip() if self.api_entry else ""
        youtube_key = self.youtube_api_entry.get().strip() if self.youtube_api_entry else ""
        youtube_handle = self.youtube_handle_entry.get().strip() if self.youtube_handle_entry else ""
        from app_config import clean_gemini_key
        from tkinter import messagebox
        try:
            key = clean_gemini_key(key)
            save_app_config({"gemini_api_key":key, "youtube_api_key":youtube_key,
                             "youtube_channel_handle":youtube_handle, "voice":self._current_voice,
                             "local_only":not bool(key)})
        except ValueError as error:
            messagebox.showwarning("Dex",str(error),parent=self.root)
            return
        except Exception:
            messagebox.showerror("Dex","Ayar kaydedilemedi. Klasörün yazma iznini kontrol et.",parent=self.root)
            return
        self.local_only = not bool(key)
        self._draw_settings_button()
        self._close_setup_ui()
        if self.on_mode_change:
            self.on_mode_change()
        self._refresh_settings_status()
        self.write_log("SYS: Otomatik mod seçildi. Gemini bağlantısı deneniyor." if key else "SYS: API ayarları güncellendi.")
        if not key:
            self.write_log("SYS: Gemini anahtarı olmadan yerel mod kullanılacak.")
