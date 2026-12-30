"""Turkish speech and conversation with local resources only."""
import datetime
import json
import os
import shutil
from pathlib import Path
import re
import threading
import subprocess
import time
from functools import lru_cache

import requests

from app_paths import APP_DIR
from actions.calendar import get_calendar_events
from actions.reminders import get_reminders, add_reminder
from actions.open_app import open_app
from actions.code_style import CODE_INSTRUCTION, code_only
from actions.sys_info import sys_info

MODELS = APP_DIR / "models"
ASR = "vosk-model-small-tr-0.3"
VOICE = "tr_TR-dfki-medium.onnx"
CHAT = "qwen3:1.7b"


BUNDLED_ASR = APP_DIR / "_internal" / "speech" / ASR


def model_path(path):
    # Prefer an ASCII relative name for Vosk on Unicode Windows profiles.
    path = path.resolve()
    if os.name != "nt" or str(path).isascii():
        return str(path)
    try:
        relative = os.path.relpath(path)
        if relative.isascii():
            return relative
    except ValueError:
        pass
    import ctypes
    short = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(path), short, len(short))
    return short.value if 0 < size < len(short) else str(path)


@lru_cache(maxsize=1)
def speech_model():
    import vosk
    vosk.SetLogLevel(-1)
    for path in (BUNDLED_ASR, MODELS / ASR):
        if not (path / "final.mdl").is_file():
            continue
        try:
            return vosk.Model(model_path(path))
        except Exception:
            continue
    raise RuntimeError("Türkçe dinleme modeli yüklenemedi. Güncel Dex kurulumunu yeniden çalıştır.")


def recognizer():
    from vosk import KaldiRecognizer
    return KaldiRecognizer(speech_model(), 16000)


def transcribe(engine, pcm):
    if engine.AcceptWaveform(pcm):
        return json.loads(engine.Result()).get("text", "").strip()
    return ""


@lru_cache(maxsize=1)
def voice():
    from piper_tts import PiperVoice
    return PiperVoice.load(MODELS / VOICE)


def synthesize(text):
    for chunk in voice().synthesize(text[:650]):
        yield chunk.sample_rate, chunk.audio_int16_bytes


def local_action(text):
    normalized = text.lower().replace("i\u0307", "i").strip(" .!?")
    if normalized in ("dex", "deks"):
        return "Buradayım, seni dinliyorum."
    normalized = re.sub(r"^(?:dex|deks)\s+", "", normalized)
    if re.search(r"\b(hava durumu|namaz|ezan|haberler|döviz|borsa|internet|youtube|whatsapp|google|web|trafik|kur fiyatı)\b", normalized):
        return "Yerel moddayım. Güncel internet verilerine erişemiyorum."
    from actions.offline_commands import match_offline_command
    command = match_offline_command(text)
    if command and command.name in ("internet_required", "get_weather"):
        return "Yerel moddayım. Bu işlem internet bağlantısı gerektirir."
    if command and command.name == "sys_info":
        return sys_info(command.argument)
    if command and command.name == "open_app":
        return open_app(command.argument)
    meeting = re.fullmatch(r"(bugün|yarın) (?:saat )?(\d{1,2})(?:[:.](\d{2}))? (.+?) takvime ekle", normalized)
    if meeting:
        from actions.calendar import add_calendar_event
        day, hour, minute, title = meeting.groups()
        if int(hour) > 23 or int(minute or 0) > 59:
            return "Geçerli bir saat belirt."
        date = datetime.date.today() + datetime.timedelta(days=int(day == "yarın"))
        when = datetime.datetime.combine(date, datetime.time(int(hour), int(minute or 0)))
        return add_calendar_event(title, when.isoformat())
    if normalized in ("takvim", "bugünkü programım", "takvimimi göster", "yarınki programım"):
        return get_calendar_events("tomorrow" if normalized.startswith("yarın") else "today")
    if normalized in ("hatırlatıcılarım", "hatırlatıcılar", "hatırlatıcılarımı göster"):
        return get_reminders("all")
    match = re.fullmatch(r"(?:bana )?(\d{1,4}|bir|iki|üç|beş|on) (dakika|saat) sonra (.+?) hatırlat", normalized)
    if match:
        amount, unit, subject = match.groups()
        count = {"bir": 1, "iki": 2, "üç": 3, "beş": 5, "on": 10}.get(amount, amount)
        minutes = int(count) * (60 if unit == "saat" else 1)
        when = datetime.datetime.now() + datetime.timedelta(minutes=minutes)
        return add_reminder(subject, when.isoformat())
    if normalized in ("merhaba", "selam", "günaydın", "iyi akşamlar"):
        return "Merhaba, seni dinliyorum."
    if normalized in ("nasılsın", "nasılsın dex"):
        return "İyiyim, teşekkür ederim. Sen nasılsın?"
    if normalized in ("saat kaç", "şu an saat kaç", "saati söyle", "saat"):
        return sys_info("time")
    if normalized in ("bugün günlerden ne", "tarih", "bugünün tarihi", "bugün ayın kaçı", "bugün hangi gün"):
        now = datetime.date.today()
        days = "Pazartesi Salı Çarşamba Perşembe Cuma Cumartesi Pazar".split()
        return f"Bugün {now:%d.%m.%Y} {days[now.weekday()]}."
    for keyword, query in (("pil|şarj", "battery"), ("ram|bellek", "ram"),
                           ("işlemci|cpu", "cpu"), ("disk|depolama", "disk"),
                           ("sistem bilgileri", "all")):
        if re.fullmatch(fr"(?:{keyword})(?: durumu| kullanımı| ne kadar| kaç| bilgisi)?", normalized):
            return sys_info(query)
    for app in ("not defteri", "hesap makinesi", "dosya gezgini", "paint",
                "ayarlar", "word", "excel", "vs code", "görev yöneticisi"):
        if re.fullmatch(re.escape(app) + r"(?:ni|yi|ı|ını|ini|yı|ü|i)? aç", normalized):
            return open_app(app)
    return None


def ensure_server(client):
    try:
        client.get("http://127.0.0.1:11434/api/version", timeout=2, allow_redirects=False)
    except requests.ConnectionError:
        exe = shutil.which("ollama.exe")
        if not exe:
            raise RuntimeError("Yerel sohbet için Ollama kurulu olmalı.")
        subprocess.Popen([exe, "serve"], creationflags=subprocess.CREATE_NO_WINDOW,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(25):
            time.sleep(0.2)
            try:
                client.get("http://127.0.0.1:11434/api/version", timeout=1, allow_redirects=False)
                return
            except requests.ConnectionError:
                continue
        raise


class LocalChat:
    def __init__(self):
        self.history = []
        self.lock = threading.Lock()

    def ask(self, text, *, code=False):
        if not code:
            answer = local_action(text)
            if answer:
                return answer
        instruction = (
            "Sen Dex adlı yardımcı bir asistansın. Kullanıcıyla doğal bir Türkçe ile konuş. "
            "Kısa ve doğru yanıt ver. Erişemediğin güncel bilgileri veya işlem sonuçlarını uydurma."
        )
        if code:
            instruction = CODE_INSTRUCTION
        with self.lock, requests.Session() as client:
            client.trust_env = False
            turn = {"role": "user", "content": text}
            messages = [{"role": "system", "content": instruction}]
            if not code:
                messages.extend(self.history)
            try:
                ensure_server(client)
                response = client.post(
                    "http://127.0.0.1:11434/api/chat",
                    json={"model": CHAT, "stream": False, "think": False,
                          "messages": messages + [turn],
                          "options": {"num_gpu": 0, "num_thread": 3, "num_ctx": 2048, "num_predict": 1024 if code else 160}},
                    timeout=(2, 100), allow_redirects=False,
                )
                response.raise_for_status()
                answer = response.json()["message"]["content"].strip()
                if not answer or response.json().get("done_reason") == "length" and code:
                    raise ValueError("incomplete")
            except (requests.RequestException, KeyError, ValueError) as exc:
                raise RuntimeError("Yerel yanıt alınamadı. Ollama ve qwen3:1.7b modelini kontrol et.") from exc
            if code:
                fence = "\x60" * 3
                if answer.startswith(fence) and answer.endswith(fence):
                    answer = answer.partition("\n")[2][:-3].strip()
                return code_only(answer)
            self.history = (self.history + [turn, {"role": "assistant", "content": answer}])[-8:]
            return answer
