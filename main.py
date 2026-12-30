#!/usr/bin/env python3
"""
Dex Gercek zamanli sesli yardimci cekirdegi
Dex
Windows ortamina uyarlanmis calisma akisi
"""

import sys
import asyncio
import datetime
import struct
import threading
import traceback
import os
import re

# Windowed PyInstaller builds have no console streams.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# MSYS2 cannot load the Windows CPython wheels used by Dex.
if __name__ == "__main__" and not getattr(sys, "frozen", False) and sys.platform == "win32":
    import sysconfig
    if sysconfig.get_platform().startswith("mingw"):
        import subprocess
        from pathlib import Path
        script = Path(__file__).resolve()
        for folder in (".venv", "venv"):
            python = script.parent / folder / "Scripts" / "python.exe"
            if python.is_file() and python.resolve() != Path(sys.executable).resolve():
                raise SystemExit(subprocess.call([str(python), str(script), *sys.argv[1:]]))
        raise SystemExit("Dex için Windows Python 3.12 gerekli. README.md içindeki kurulum adımlarını izleyin.")

import pyaudio  # type: ignore[reportMissingModuleSource]
from google import genai  # type: ignore[reportMissingImports]
from google.genai import types  # type: ignore[reportMissingImports]

from app_config import get_app_config_value
from app_paths import APP_DIR
from audio_input import (
    DEFAULT_INPUT_DEVICE_ID,
    AudioInputDevice,
    MicrophoneGain,
    convert_pcm16_to_live_rate,
    list_audio_input_devices,
    open_capture,
    load_selected_audio_input,
    save_selected_audio_input,
)
from ui import DexUI, _remove_cursor_target_line
from voice_runtime import VoiceRuntime, explain_error
from memory.memory_manager import load_memory, update_memory, delete_memory, format_memory_for_prompt
from actions.open_app import open_app
from actions.sys_info  import sys_info
from actions.calendar import get_calendar_events, add_calendar_event, delete_calendar_event
from actions.reminders import get_reminders, add_reminder
from actions.browser   import browser_control
from actions.shell     import shell_run
from actions.whatsapp  import send_whatsapp_message, save_whatsapp_contact
from actions.media     import play_media
from actions.weather   import get_weather_summary
from actions.screen_vision import analyze_screen, solve_screen_question
from actions.screen_commands import get_screen_command_action, is_screen_command_prefix
from actions.youtube_stats import get_youtube_channel_report
from actions.code_writer import write_code_file
from actions.code_style import CODE_INSTRUCTION, code_only
from actions.shutdown import (
    ambiguous_caption, confirm_voice_shutdown, is_dex_shutdown, is_local_voice_shutdown,
    may_recheck_audio, normalize_command, shutdown_dex,
)
from actions.close_apps import (
    close_all_apps_except_dex,
    is_close_all_apps_command,
    is_close_all_apps_command_prefix,
)
from actions.prayer_reminder import get_next_prayer_message
from wakeup_listener import WakeGestureListener

# ── Paths ───────────────────────────────────────────────────────────────────
BASE_DIR        = APP_DIR
PROMPT_PATH     = BASE_DIR / "core" / "prompt.txt"


CONTROL_TOKEN_RE = re.compile(r"<ctrl\d+>", re.IGNORECASE)

# ── Model ───────────────────────────────────────────────────────────────────
LIVE_MODEL = "gemini-2.5-flash-native-audio-latest"

# ── Audio ───────────────────────────────────────────────────────────────────
FORMAT           = pyaudio.paInt16
CHANNELS         = 1
SEND_SAMPLE_RATE = 16000
CHUNK_SIZE       = 640
SEND_AUDIO_MIME_TYPE = f"audio/pcm;rate={SEND_SAMPLE_RATE}"
pya = None


def get_pyaudio():
    global pya
    if pya is None:
        try:
            pya = pyaudio.PyAudio()
        except (OSError, RuntimeError):
            return None
    return pya


get_pyaudio()


def _capture_frame_count(sample_rate: int) -> int:
    return max(1, round(sample_rate * CHUNK_SIZE / SEND_SAMPLE_RATE))

# ── Tool tanımları ──────────────────────────────────────────────────────────
TOOL_DECLARATIONS = [
    {"name": "daily_prayer_times", "description": "Bugünün tüm namaz vakitlerini getirir.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {
        "name": "open_app",
        "description": "Windows'ta herhangi bir uygulamayı açar. Spotify, Chrome, Terminal, Dosya Gezgini, VS Code vb.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Uygulama adı (örn. 'Spotify', 'Chrome', 'Terminal')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "sys_info",
        "description": "Sistem bilgisi alır: pil durumu, CPU, RAM, disk, saat, tarih, ağ bağlantısı.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "battery | cpu | ram | disk | time | date | network | all"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "get_weather",
        "description": (
            "Anlik hava durumunu ozetler. Varsayilan konum Istanbul'dur. "
            "Kullanici hava durumunu, sicakligi veya yagmur durumunu sordugunda kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "location": {
                    "type": "STRING",
                    "description": "Sehir veya konum. Bos birakilirsa Istanbul kullanilir."
                }
            }
        }
    },
    {
        "name": "get_calendar_events",
        "description": (
            "Yerel Dex takvimi etkinliklerini okur. "
            "Bugun, yarin, siradaki etkinlik veya yaklasan ajandayi ozetler. "
            "Kullanici toplanti, takvim, ajanda, etkinlik veya gunluk programini sordugunda kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "today | tomorrow | next | agenda | week | all"
                    )
                },
                "limit": {
                    "type": "NUMBER",
                    "description": "Maksimum etkinlik sayisi"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "add_calendar_event",
        "description": (
            "Yerel Dex takvimi servisine yeni etkinlik ekler. "
            "Kullanici toplanti, randevu, takvime ekleme veya etkinlik olusturma isterse kullan. "
            "Baslangic tarihini gercek tarih/saat olarak ver; bitis verilmezse varsayilan sure kullanilir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Etkinlik basligi. Ornek: 'Disci Randevusu'"
                },
                "start_iso": {
                    "type": "STRING",
                    "description": "Baslangic tarih/saat. ISO veya yyyy-MM-dd HH:mm formatinda."
                },
                "end_iso": {
                    "type": "STRING",
                    "description": "Bitis tarih/saat. Opsiyonel."
                },
                "location": {
                    "type": "STRING",
                    "description": "Etkinlik konumu. Opsiyonel."
                },
                "notes": {
                    "type": "STRING",
                    "description": "Etkinlik notlari. Opsiyonel."
                },
                "calendar_name": {
                    "type": "STRING",
                    "description": "Eklenecek takvim adi. Opsiyonel."
                },
                "all_day": {
                    "type": "BOOLEAN",
                    "description": "true ise tum gun etkinligi olusturur."
                }
            },
            "required": ["title", "start_iso"]
        }
    },
    {
        "name": "delete_calendar_event",
        "description": (
            "Yerel Dex takvimi servisinden etkinlik siler. "
            "Kullanici bir toplantiyi, randevuyu veya takvim kaydini silmek istediginde kullan. "
            "Ayni ada birden fazla etkinlik varsa dogru kaydi bulmak icin baslangic tarihini gercek tarih/saat olarak ver."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Silinecek etkinlik basligi. Ornek: 'Disci Randevusu'"
                },
                "start_iso": {
                    "type": "STRING",
                    "description": "Opsiyonel tarih/saat. Ayni isimli birden fazla etkinligi ayirt etmek icin kullan."
                },
                "calendar_name": {
                    "type": "STRING",
                    "description": "Opsiyonel takvim adi"
                },
                "delete_all_matches": {
                    "type": "BOOLEAN",
                    "description": "true ise eslesen tum etkinlikleri siler"
                }
            },
            "required": ["title"]
        }
    },
    {
        "name": "get_reminders",
        "description": (
            "Yerel Dex hatırlatıcıları listesini okur. "
            "Bugunku, yaklasan, geciken veya tum acik animsaticilari ozetler. "
            "Kullanici hatirlatma, animsatici, reminder veya yapilacaklar listesini sordugunda kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "today | upcoming | overdue | all | next"
                },
                "limit": {
                    "type": "NUMBER",
                    "description": "Maksimum animsatici sayisi"
                },
                "list_name": {
                    "type": "STRING",
                    "description": "Istenirse belirli bir animsatici listesi adi"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "add_reminder",
        "description": (
            "Yerel Dex hatırlatıcıları uygulamasina yeni bir animsatici ekler. "
            "Kullanici 'hatirlat', 'animsatici ekle', 'reminder kur' dediginde kullan. "
            "Goreli zaman ifadelerini bugunku tarih baglamina gore due_iso alanina ISO formatinda cevir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "title": {
                    "type": "STRING",
                    "description": "Animsatici basligi"
                },
                "due_iso": {
                    "type": "STRING",
                    "description": "Opsiyonel tarih/saat. Ornek: 2026-04-13T09:00 veya tum gun icin 2026-04-13"
                },
                "notes": {
                    "type": "STRING",
                    "description": "Opsiyonel not"
                },
                "list_name": {
                    "type": "STRING",
                    "description": "Opsiyonel animsatici listesi"
                },
                "priority": {
                    "type": "STRING",
                    "description": "low | medium | high"
                },
                "all_day": {
                    "type": "BOOLEAN",
                    "description": "Tum gun animsatici ise true"
                }
            },
            "required": ["title"]
        }
    },
    {
        "name": "browser_control",
        "description": "Tarayıcıda URL açar, Google'da arama yapar veya YouTube'da ilk sonucu doğrudan oynatır.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "open_url | search | play_youtube"},
                "url":    {"type": "STRING", "description": "Açılacak URL (open_url için)"},
                "query":  {"type": "STRING", "description": "Arama sorgusu (search veya play_youtube için)"}
            },
            "required": ["action"]
        }
    },
    {
        "name": "shell_run",
        "description": "Windows komut satırı komutu çalıştırır. Dosya işlemleri, sistem yönetimi.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "command": {
                    "type": "STRING",
                    "description": "Çalıştırılacak komut"
                }
            },
            "required": ["command"]
        }
    },
    {
        "name": "play_media",
        "description": (
            "YouTube, Spotify veya Spotify/YouTube'da şarkı, müzik veya video açar. "
            "Kullanıcı belirli bir platform söylerse onu kullan. "
            "Belirtmezse uygun olanı dene. "
            "Kullanıcı 'çal', 'oynat', 'aç' diyorsa autoplay=true kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Şarkı, sanatçı, albüm veya video arama ifadesi"
                },
                "provider": {
                    "type": "STRING",
                    "description": "auto | youtube | spotify | apple_music"
                },
                "autoplay": {
                    "type": "BOOLEAN",
                    "description": "true ise mümkünse doğrudan oynatır"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "get_youtube_channel_report",
        "description": (
            "YouTube kanalinin public istatistiklerini ve son videolarin performansini raporlar. "
            "Kullanici kanal istatistiklerini, abone sayisini, son videolarini, buyume hizini "
            "veya YouTube analizini sordugunda kullan. Bu arac Studio yerine public YouTube Data API verisini kullanir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": (
                        "Dogal dilde analiz istegi. Ornek: "
                        "'YouTube istatistiklerim nasil', 'son videolarimi analiz et', "
                        "'kanal buyumemi ozetle'"
                    )
                },
                "handle": {
                    "type": "STRING",
                    "description": (
                        "Opsiyonel kanal handle'i, kanal linki veya kanal ID'si. "
                        "Bos birakilirsa ayarlardaki youtube_channel_handle kullanilir."
                    )
                },
                "video_limit": {
                    "type": "NUMBER",
                    "description": "Analize dahil edilecek son video sayisi. Varsayilan 6."
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "analyze_screen",
        "description": (
            "Aktif pencerenin ekran goruntusunu alip Gemini vision ile analiz eder. "
            "Kullanici ekranda ne oldugunu, bir hatayi, gorunen metni, butonlari veya pencere icerigini sordugunda kullan. "
            "Bu surum yalnizca aktif pencereyi destekler."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {
                    "type": "STRING",
                    "description": "Kullanicinin ekranla ilgili sorusu. Ornek: 'Bu hatayi oku', 'Ekranda ne var?'"
                },
                "target": {
                    "type": "STRING",
                    "description": "Su an sadece active_window desteklenir."
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "solve_screen_question",
        "description": "Aktif pencerenin ekran görüntüsünü alır ve ekrandaki soruyu çözmeye çalışır.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "question": {
                    "type": "STRING",
                    "description": "Ekrandaki sorunun açıklaması veya kullanıcı isteği. Boş bırakılabilir."
                },
                "target": {
                    "type": "STRING",
                    "description": "Su an sadece active_window desteklenir."
                }
            }
        }
    },
    {
        "name": "move_cursor_to_screen_answer",
        "description": (
            "Kullanıcı imleci ekrandaki cevap veya doğru şıkkın üzerine götürmesini istediğinde kullan. "
            "target_text verilirse onu hedefler; boş bırakılırsa en son çözülen ekran sorusunun doğru şıkkını bulup hedefler. "
            "Ekrandaki cevapla eşleşme yoksa imleç hareket etmez."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target_text": {
                    "type": "STRING",
                    "description": "İsteğe bağlı tam hedef, ör. 'B) n - 3/2'. Son ekran çözümünü kullanmak için boş bırak."
                }
            }
        }
    },
    {
        "name": "get_next_prayer_time",
        "description": "Bir sonraki ezanın hangi namaz için olduğunu ve mevcut zamana göre kaç dakika sonra olduğunu söyler.",
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    },
    {
        "name": "write_code_file",
        "description": "Belirtilen dosyaya kod yazar ve isteğe bağlı olarak VS Code'da açar.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "file_path": {
                    "type": "STRING",
                    "description": "Kaydedilecek dosyanın tam veya göreli yolu"
                },
                "code": {
                    "type": "STRING",
                    "description": "Dosyaya yazılacak kod içeriği"
                },
                "open_in_editor": {
                    "type": "BOOLEAN",
                    "description": "true ise dosyayı VS Code'da açar"
                }
            },
            "required": ["file_path", "code"]
        }
    },
    {
        "name": "save_memory",
        "description": "Kullanıcı hakkında önemli bilgiyi kalıcı belleğe kaydeder. İsim, tercihler, projeler vb. duyunca sessizce çağır.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": "identity | preferences | projects | notes"
                },
                "key":   {"type": "STRING", "description": "Kısa anahtar (örn. 'name')"},
                "value": {"type": "STRING", "description": "Değer (İngilizce)"}
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "delete_memory",
        "description": (
            "Kalici hafizadaki bir kaydi siler. "
            "Kullanici 'bunu hafizandan kaldir', 'unut', 'sil' gibi bir sey derse kullan. "
            "Mumkunse category ve key ile sil; emin degilsen match_text ile ilgili kaydi bulup kaldir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": "Kaydin kategorisi. Ornek: notes | identity | preferences | projects"
                },
                "key": {
                    "type": "STRING",
                    "description": "Silinecek anahtar. Ornek: claude_limit_refresh"
                },
                "match_text": {
                    "type": "STRING",
                    "description": "Kaydi bulmak icin kullanilacak dogal dil parcasi. Ornek: 'claude ai limit yenilenmesi'"
                }
            }
        }
    },
    {
        "name": "send_whatsapp_message",
        "description": "WhatsApp mesajını yalnızca taslak olarak açar. Kayıtlı kişi adını veya kullanıcının verdiği numarayı kullan. Gönder tuşuna kullanıcı basar.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "recipient_name": {
                    "type": "STRING",
                    "description": "Kayıtlı kişi adı, Türkçe hâl ekleri çıkarılmış biçimde. 'ikizime' -> 'İkizim'."
                },
                "phone_number": {
                    "type": "STRING",
                    "description": "Uluslararası telefon numarası. Örn: +905551112233"
                },
                "message": {
                    "type": "STRING",
                    "description": "Gönderilecek mesaj içeriği"
                },
                "app_target": {
                    "type": "STRING",
                    "description": "desktop | web | auto. Varsayılan auto, tercihen desktop."
                }
            }
        }
    },
    {
        "name": "save_whatsapp_contact",
        "description": (
            "Sık kullanılan bir WhatsApp kişisini adı ve telefon numarasıyla kalıcı belleğe kaydeder. "
            "Kullanıcı bir kişiyi 'annem', 'Ahmet', 'iş ortağım' gibi tekrar kullanılacak şekilde tanımladığında kullan."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "display_name": {
                    "type": "STRING",
                    "description": "Kaydedilecek kişi adı. Örn: 'Annem', 'Ahmet'"
                },
                "phone_number": {
                    "type": "STRING",
                    "description": "Uluslararası telefon numarası. Örn: +905551112233"
                },
                "aliases": {
                    "type": "STRING",
                    "description": "Virgülle ayrılmış alternatif hitaplar. Örn: 'anne, annem, mom'"
                }
            },
            "required": ["display_name", "phone_number"]
        }
    },
    {
        "name": "shutdown_dex",
        "description": "Yalnızca kullanıcı açıkça Dex'in kendisini kapatmayı emrettiğinde çağır. Bilgisayar, başka uygulamalar, olumsuz ifadeler, alıntılar ve sorular için çağırma. İşlemi Dex yönetir, sesli yanıt verme.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "spoken_command": {
                    "type": "STRING",
                    "description": "Kullanıcının söylediği komutun tamamı. Duyduğun Türkçe sözcükleri aynen aktar, tahmin etme."
                }
            },
            "required": ["spoken_command"]
        }
    },
    {
        "name": "close_all_apps_except_dex",
        "description": (
            "Kullanıcı tüm/bütün uygulamaları kapatmasını istediğinde çağır. "
            "Dex ve Windows'un temel sistem/kabuk bileşenleri açık kalır; "
            "yanıt vermeyen kullanıcı uygulamaları zorla kapatılabilir ve kaydedilmemiş çalışmalar kaybolabilir."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {}
        }
    }
]


def get_api_key() -> str:
    return str(get_app_config_value("gemini_api_key", "") or "")


def generate_inline_code(prompt: str) -> str:
    api_key = get_api_key().strip()
    if not api_key:
        raise RuntimeError("Gemini API anahtarı yapılandırılmamış.")

    import requests
    for model in ("gemini-2.5-flash-lite", "gemini-3.1-flash-lite"):
        try:
            response = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key},
                json={
                    "systemInstruction": {"parts": [{"text": CODE_INSTRUCTION}]},
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096},
                },
                timeout=(4, 12),
                allow_redirects=False,
            )
            response.raise_for_status()
            break
        except requests.RequestException as exc:
            if model == "gemini-3.1-flash-lite" or (
                exc.response is not None and exc.response.status_code in (400, 401, 403)
            ):
                raise
    candidates = response.json().get("candidates", [])
    if not candidates or candidates[0].get("finishReason") != "STOP":
        raise RuntimeError("Kod tamamlanamadı.")
    generated = "".join(
        part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])
        if not part.get("thought")
    ).strip()
    fenced = re.fullmatch(r"```[^\n]*\n(.*?)\n```", generated, re.DOTALL)
    if fenced:
        generated = fenced.group(1).strip()
    if not generated:
        raise RuntimeError("Gemini boş kod yanıtı döndürdü.")
    return code_only(generated)


def load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception:
        return (
            "Sen Dex'sin — Windows'ta çalışan kişisel AI asistanı. "
            "Türkçe konuş. Kısa ve net yanıtlar ver. "
            "Araçları kullanarak görevleri tamamla, asla taklit etme."
        )


class DexLive(VoiceRuntime):
    def __init__(
        self,
        ui: DexUI,
        input_devices: list[AudioInputDevice] | None = None,
        wake_listener: WakeGestureListener | None = None,
    ):
        self.ui             = ui
        self.session        = None
        self.out_queue      = None
        self._loop          = None

        self.ui.on_analyze_screen = self._on_analyze_screen
        self.ui.on_text_command  = self._on_text_command
        self.ui.on_pause_toggle  = self._on_pause_toggle
        self.ui.on_effects_state_change = self._on_effects_state_change
        self.ui.on_solve_question = self._on_solve_question
        self.ui.on_inline_write = self._on_inline_write
        self._paused             = bool(getattr(ui, "paused", False))
        self._microphone_warned = False
        self._microphone_signal_seen = False
        self._last_user_text     = ""
        self._input_devices = {
            device.identifier: device for device in (input_devices or [])
        }
        self._default_input_device = self._input_devices.get(
            DEFAULT_INPUT_DEVICE_ID,
            AudioInputDevice(
                DEFAULT_INPUT_DEVICE_ID,
                "Windows varsayılanı",
                None,
                SEND_SAMPLE_RATE,
                CHANNELS,
            ),
        )
        selected_device_id = getattr(
            ui, "selected_microphone_id", DEFAULT_INPUT_DEVICE_ID
        )
        self._selected_input_device = self._input_devices.get(
            selected_device_id, self._default_input_device
        )
        self._selected_input_device_id = self._selected_input_device.identifier
        self.wake_listener = wake_listener
        
        # Namaz uyarı sistemi
        self._init_runtime()

    def _on_pause_toggle(self, paused: bool):
        self._paused = bool(paused)
        if self._paused:
            self._recent_audio.clear()
            if getattr(self, "_loop", None):
                self._loop.call_soon_threadsafe(self._stop_output)
            self.ui.set_state("PAUSED")
        else:
            self.ui.set_state("LISTENING")

    def _on_effects_state_change(self, enabled: bool):
        pass

    def select_input_device(self, identifier: str):
        device = self._input_devices.get(identifier)
        if device is None:
            raise ValueError(f"Bilinmeyen mikrofon aygıtı: {identifier}")
        self._selected_input_device = device
        self._selected_input_device_id = identifier
        self.ui.write_log(f"SYS: Mikrofon seçildi: {device.label}")

    async def _open_input_stream(self, device: AudioInputDevice):
        backend = get_pyaudio()
        if backend is None:
            raise OSError("Mikrofon açılamadı.")
        stream, rate, channels = await asyncio.to_thread(
            open_capture, backend, device, FORMAT, _capture_frame_count,
            prefer_native=getattr(self, "_retry_native_input", None) == device.identifier)
        self._capture_rate, self._capture_channels = rate, channels
        return stream

    def _focus_ui_section_for_tool(self, tool_name: str, args: dict):
        if tool_name == "sys_info":
            query = str(args.get("query", "")).strip().lower()
            if query in {"time", "saat", "zaman", "date", "tarih"}:
                self.ui.focus_panel("time", duration_ms=5200)
            else:
                self.ui.focus_panel("system", duration_ms=5200)
        elif tool_name == "get_weather":
            self.ui.focus_panel("weather", duration_ms=5600)

    def _on_text_command(self, text: str):
        if self._paused and not self._is_explicit_shutdown_command(text):
            return
        normalized = str(text or "").strip()
        if self._handle_local_command(normalized):
            return
        self.ui.write_log(f"Siz: {text}")
        if not self._loop:
            self.ui.write_log("SYS: Dex hazırlanıyor.")
            return
        if not self.session or self.ui.local_only:
            self._loop.call_soon_threadsafe(self._queue_local, normalized)
            return
        asyncio.run_coroutine_threadsafe(self._send_text(self.session, normalized), self._loop)

    async def _send_text(self, session, text):
        # Keep each tool call associated with the text that initiated its turn.
        if not hasattr(self, "_typed_lock"):
            self._typed_lock = asyncio.Lock()
        async with self._typed_lock:
            if self.ui.local_only or self.session is not session or self._paused:
                return
            self._last_user_text = text
            if hasattr(self, "_recent_audio"):
                self._recent_audio.clear()
            self._typed_done = asyncio.Event()
            try:
                await session.send_realtime_input(text=text)
                await asyncio.wait_for(self._typed_done.wait(), timeout=90)
            except Exception as exc:
                self.ui.write_log(f"SYS: Metin yanıtı tamamlanamadı. {explain_error(exc)}")
                if self.session is session:
                    self.reconfigure.set()
            finally:
                self._typed_done = None

    def _on_inline_write(self, prompt: str) -> str:
        if self._paused:
            raise RuntimeError("Dex duraklatılmış durumda.")
        import requests
        code = None
        if not self.ui.local_only and not self.gemini_blocked and get_api_key().strip():
            try:
                code = generate_inline_code(prompt)
            except requests.RequestException as exc:
                if exc.response is not None and exc.response.status_code not in (401, 403, 404, 408, 429) and exc.response.status_code < 500:
                    raise
                self.ui.write_log("SYS: Gemini'ye erişilemedi. Kod yerel olarak hazırlanıyor.")
        if code is None and not self._paused:
            code = self.chat.ask(prompt, code=True)
        if self._paused:
            raise RuntimeError("Dex duraklatıldı, kod eklenmedi.")
        return code

    def _on_analyze_screen(self):
        if self._paused or self.ui.local_only or self.gemini_blocked or not get_api_key().strip():
            self.ui.write_log("SYS: Ekran analizi için çevrimiçi mod gerekli.")
            return
        try:
            self.ui.set_state("ANALYZING")
            self.ui.write_log("Dex: " + analyze_screen("Ekranı analiz et", "active_window"))
        except Exception as exc:
            self.ui.write_log(f"ERR: Ekran analizi tamamlanamadı. {exc}")
        finally:
            self.ui.set_state("LISTENING")

    def _on_solve_question(self):
        """Global '-' hotkey: solve the visible question without speaking."""
        if self._paused:
            self.ui.write_log("⚠️ Dex duraklatılmış, ekran analiz edilemiyor.")
            return

        if self.ui.local_only or self.gemini_blocked or not get_api_key().strip():
            self.ui.write_log("SYS: Ekran analizi için çevrimiçi mod gerekli.")
            return

        try:
            # MOR renk - Ekran analiz ediliyor
            self.ui.set_state("ANALYZING")
            # İyileştirilmiş prompt - Daha doğru cevaplar
            question_prompt = (
                "Bu ekrandaki soruyu AYRINTILI ŞEKİLDE analiz et. "
                "Görüntüdeki TÜM METİN, FORMÜL, DENKLEM, SAYILAR ve GÖRSELLER'i dikkatle oku. "
                "Soruyu tam olarak anladıktan sonra AÇIKLAMALI ve DETAYLI şekilde cevapla. "
                "Eğer işlem adımları varsa her adımı sırasıyla göster. "
                "Son olarak NET cevabı başa koy."
            )

            result = solve_screen_question(question_prompt, "active_window")

            if result:
                self.ui.show_answer_and_move_cursor(result)
            else:
                self.ui.write_log("❌ Ekran analiz edilemedi")
        except Exception as e:
            self.ui.write_log(f"❌ Ekran analizi hatası: {e}")
        finally:
            if getattr(self.ui, "_dex_state", "") == "ANALYZING":
                self.ui.set_state("LISTENING")

    _normalize_command_text = staticmethod(normalize_command)
    _is_explicit_shutdown_command = staticmethod(is_dex_shutdown)

    def _is_local_command_prefix(self, text: str) -> bool:
        normalized = self._normalize_command_text(text)
        if is_screen_command_prefix(text) or is_close_all_apps_command_prefix(text):
            return True
        phrases = (
            "dex gorunmez", "dex gizlen", "dex kaybol", "dex saklan",
            "gorunmez ol", "gizlen", "kaybol", "saklan",
            "dex ortaya cik", "dex gorunur ol", "dex gorun", "ortaya cik",
            "gorunur ol", "gorun", "goster", "show", "restore", "hide", "minimize",
            "dex kapan", "kapan", "dex kapatilsin", "uygulama kapat",
            "dex'i kapat", "kapat", "cik",
        )
        return bool(normalized) and any(phrase.startswith(normalized) for phrase in phrases)

    def _handle_visibility_command(self, text: str) -> bool:
        normalized = self._normalize_command_text(text)
        hide_phrases = [
            "dex gorunmez",
            "dex gizlen",
            "dex kaybol",
            "dex saklan",
            "gorunmez ol",
            "gizlen",
            "kaybol",
            "saklan",
            "hide",
            "minimize",
        ]
        show_phrases = [
            "dex ortaya cik",
            "dex gorunur ol",
            "dex gorun",
            "ortaya cik",
            "gorunur ol",
            "gorun",
            "show",
            "restore",
            "goster",
        ]

        for phrase in hide_phrases:
            if normalized in (phrase, "dex "+phrase):
                print(f"[Visibility] Hide komutu tespit: {phrase}")
                self.ui.write_log("SYS: Dex arka plana gizleniyor...")
                self.ui.root.after(0, self.ui.hide_app)
                return True
        for phrase in show_phrases:
            if normalized in (phrase, "dex "+phrase):
                print(f"[Visibility] Show komutu tespit: {phrase}")
                self.ui.write_log("SYS: Dex görünür duruma getiriliyor...")
                self.ui.root.after(0, self.ui.show_app)
                return True
        return False

    def _handle_local_command(self, text: str, *, offline_voice=False) -> bool:
        if is_dex_shutdown(text) or (offline_voice and is_local_voice_shutdown(text)):
            shutdown_dex(self.ui)
            return True
        screen = get_screen_command_action(normalize_command(text))
        if screen:
            callback = self.ui._solve_screen_question if screen == "solve" else self.ui._analyze_screen
            self.ui.root.after(0, callback)
            return True
        if self._handle_visibility_command(text):
            return True

        if not offline_voice and is_close_all_apps_command(text):
            self.ui.write_log("SYS: Dex hariç açık uygulamalar kapatılıyor...")

            def close_apps_worker():
                result = close_all_apps_except_dex()
                self.ui.root.after(0, self.ui.write_log, f"SYS: {result}")

            threading.Thread(target=close_apps_worker, daemon=True).start()
            return True

        return False

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.ui.write_debug(f"{tool_name}: {short}", level="ERROR")
        self.ui.set_state("ERROR")

    @staticmethod
    def _result_looks_like_error(result) -> bool:
        text = str(result or "").strip().lower()
        if not text:
            return False
        error_markers = (
            "hata",
            "error",
            "alinamadi",
            "alınamadı",
            "bulunamadi",
            "bulunamadı",
            "acilamadi",
            "açılamadı",
            "tamamlanamadi",
            "tamamlanamadı",
            "gecersiz",
            "geçersiz",
            "izin gerekiyor",
            "izin gerekli",
            "baglanti",
            "bağlantı",
            "gerekli.",
            "yapılmadı", "gönderilmedi", "başlatılamadı", "iptal edildi", "taşınamadı", "taşınmadı",
        )
        return any(marker in text for marker in error_markers)

    @staticmethod
    def _should_play_success_sfx(tool_name: str, args: dict, result) -> bool:
        if DexLive._result_looks_like_error(result) or not result:
            return False
        action_tools = {
            "open_app",
            "add_calendar_event",
            "add_reminder",
            "delete_calendar_event",
            "remove_calendar_event",
        }
        if tool_name in action_tools:
            return True

        return False

    @staticmethod
    def _clean_transcript_text(text: str) -> tuple[str, bool]:
        raw = str(text or "")
        had_noise = False
        if CONTROL_TOKEN_RE.search(raw):
            had_noise = True
            raw = CONTROL_TOKEN_RE.sub(" ", raw)
        cleaned = []
        for ch in raw:
            if ch in "\n\r\t" or ord(ch) >= 32:
                cleaned.append(ch)
            else:
                had_noise = True
        normalized = " ".join("".join(cleaned).split())
        return normalized.strip(), had_noise

    def _build_config(self) -> types.LiveConnectConfig:
        memory  = load_memory()
        mem_str = format_memory_for_prompt(memory)
        sys_p   = load_system_prompt()
        now     = datetime.datetime.now()
        time_ctx = f"[ŞU ANKİ ZAMAN]\n{now.strftime('%A, %d %B %Y — %H:%M')}\n\n"

        parts = [time_ctx]
        if mem_str:
            parts.append(mem_str + "\n\n")
        parts.append(sys_p)

        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=get_app_config_value("voice", "Charon") or "Charon"
                    )
                )
            ),
            output_audio_transcription={},
            input_audio_transcription={},
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    start_of_speech_sensitivity=(
                        types.StartSensitivity.START_SENSITIVITY_HIGH
                    ),
                    end_of_speech_sensitivity=(
                        types.EndSensitivity.END_SENSITIVITY_HIGH
                    ),
                    prefix_padding_ms=320,
                    silence_duration_ms=800,
                )
            ),
            system_instruction="\n".join(parts),
            tools=[{"function_declarations": TOOL_DECLARATIONS}],
        )

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        if name in ("analyze_screen", "solve_screen_question"):
            ui = getattr(self, "ui", None)
            if not ui or getattr(ui, "local_only", False) or getattr(self, "_paused", False):
                return types.FunctionResponse(id=fc.id, name=name, response={"result": "Ekran analizi yalnızca etkin çevrimiçi oturumda kullanılabilir."})
            if get_screen_command_action(getattr(self, "_last_user_text", "")):
                return types.FunctionResponse(id=fc.id, name=name, response={"result": "Bu ekran komutunu Dex zaten işliyor."})
        args = dict(fc.args or {})
        print(f"[DEX] Tool: {name}")
        self.ui.set_state("THINKING")

        loop   = asyncio.get_event_loop()
        result = "Tamam."
        had_exception = False

        try:
            if name == "write_code_file":
                r = await loop.run_in_executor(
                    None,
                    lambda: write_code_file(
                        args.get("file_path", ""),
                        args.get("code", ""),
                        bool(args.get("open_in_editor", False)),
                    ),
                )
                result = r or "Kod dosyası kaydedildi."

            elif name == "daily_prayer_times":
                from actions.prayer_times import format_prayer_times_display
                result = "\n".join(await asyncio.to_thread(format_prayer_times_display))

            elif name == "get_next_prayer_time":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_next_prayer_message(),
                )
                result = r or "Bir sonraki namaz saati hesaplanamadi."

            elif name == "save_memory":
                cat = args.get("category", "notes")
                key = args.get("key", "")
                val = args.get("value", "")
                if key and val:
                    update_memory({cat: {key: {"value": val}}})
                    print(f"[Memory] 💾 {cat}/{key} = {val}")
                result = "ok"

            elif name == "delete_memory":
                result = delete_memory(
                    args.get("category", ""),
                    args.get("key", ""),
                    args.get("match_text", ""),
                )

            elif name == "open_app":
                r = await loop.run_in_executor(
                    None, lambda: open_app(args.get("app_name", "")))
                result = r or f"{args.get('app_name')} açıldı."

            elif name == "sys_info":
                self._focus_ui_section_for_tool(name, args)
                r = await loop.run_in_executor(
                    None, lambda: sys_info(args.get("query", "all")))
                result = r or "Bilgi alındı."

            elif name == "get_weather":
                self._focus_ui_section_for_tool(name, args)
                r = await loop.run_in_executor(
                    None, lambda: get_weather_summary(args.get("location") or None))
                result = r or "Hava durumu bilgisi alindi."

            elif name == "get_calendar_events":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_calendar_events(
                        args.get("query", "today"),
                        int(args.get("limit", 6) or 6),
                    ),
                )
                result = r or "Takvim bilgisi alindi."

            elif name == "add_calendar_event":
                r = await loop.run_in_executor(
                    None,
                    lambda: add_calendar_event(
                        args.get("title", ""),
                        args.get("start_iso", ""),
                        args.get("end_iso", ""),
                        args.get("notes", ""),
                        args.get("location", ""),
                        args.get("calendar_name", ""),
                        bool(args.get("all_day", False)),
                    ),
                )
                result = r or "Takvim etkinligi eklendi."

            elif name == "delete_calendar_event":
                r = await loop.run_in_executor(
                    None,
                    lambda: delete_calendar_event(
                        args.get("title", ""),
                        args.get("start_iso", ""),
                        args.get("calendar_name", ""),
                        bool(args.get("delete_all_matches", False)),
                    ),
                )
                result = r or "Takvim etkinligi silindi."

            elif name == "get_reminders":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_reminders(
                        args.get("query", "upcoming"),
                        int(args.get("limit", 8) or 8),
                        args.get("list_name", ""),
                    ),
                )
                result = r or "Animsatici bilgisi alindi."

            elif name == "add_reminder":
                r = await loop.run_in_executor(
                    None,
                    lambda: add_reminder(
                        args.get("title", ""),
                        args.get("due_iso", ""),
                        args.get("notes", ""),
                        args.get("list_name", ""),
                        args.get("priority", ""),
                        bool(args.get("all_day", False)),
                    ),
                )
                result = r or "Animsatici eklendi."

            elif name == "browser_control":
                r = await loop.run_in_executor(
                    None, lambda: browser_control(
                        args.get("action"),
                        args.get("url"),
                        args.get("query")
                    ))
                result = r or "Tamam."

            elif name == "shell_run":
                r = await loop.run_in_executor(
                    None, lambda: shell_run(args.get("command", "")))
                result = r or "Komut çalıştırıldı."

            elif name == "play_media":
                r = await loop.run_in_executor(
                    None,
                    lambda: play_media(
                        args.get("query", ""),
                        args.get("provider", "auto"),
                        bool(args.get("autoplay", True)),
                    ),
                )
                result = r or "Medya oynatma başlatıldı."

            elif name == "get_youtube_channel_report":
                r = await loop.run_in_executor(
                    None,
                    lambda: get_youtube_channel_report(
                        args.get("query", "overview"),
                        args.get("handle", ""),
                        int(args.get("video_limit", 6) or 6),
                    ),
                )
                result = r or "YouTube kanal raporu alindi."

            elif name == "analyze_screen":
                r = await loop.run_in_executor(
                    None,
                    lambda: analyze_screen(
                        args.get("query", "Ekranda ne var?"),
                        args.get("target", "active_window"),
                    ),
                )
                result = r or "Ekran analizi tamamlandi."

            elif name == "solve_screen_question":
                question = args.get("question", "Ekrandaki soruyu çöz")
                r = await loop.run_in_executor(
                    None,
                    lambda: solve_screen_question(
                        question,
                        args.get("target", "active_window"),
                    ),
                )
                result = r or "Ekrandaki soru çözülemedi."
                if r:
                    self.ui.show_answer_and_move_cursor(r)
                    result = _remove_cursor_target_line(r)

            elif name == "move_cursor_to_screen_answer":
                result = await asyncio.to_thread(
                    self.ui.move_cursor_to_screen_answer,
                    args.get("target_text", ""),
                )

            elif name == "send_whatsapp_message":
                r = await loop.run_in_executor(
                    None,
                    lambda: send_whatsapp_message(
                        args.get("message", ""),
                        args.get("phone_number", ""),
                        args.get("recipient_name", ""),
                        False,
                        args.get("app_target", "auto"),
                    ),
                )
                result = r or "WhatsApp işlemi tamamlandı."

            elif name == "save_whatsapp_contact":
                r = await loop.run_in_executor(
                    None,
                    lambda: save_whatsapp_contact(
                        args.get("display_name", ""),
                        args.get("phone_number", ""),
                        args.get("aliases", ""),
                    ),
                )
                result = r or "WhatsApp kişisi kaydedildi."

            elif name == "shutdown_dex":
                # Tool calls can precede, or arrive in the middle of, the caption.
                # Only the completed user turn is allowed to close the UI.
                return types.FunctionResponse(id=fc.id, name=name, response={
                    "result": "Dex komutu yerelde işleyecek. Sesli yanıt verme."})

            elif name == "close_all_apps_except_dex":
                if is_close_all_apps_command(self._last_user_text):
                    result = await asyncio.to_thread(close_all_apps_except_dex)
                else:
                    result = "Hata: Uygulamaları kapatma isteği doğrulanamadı."

            else:
                result = f"Bilinmeyen araç: {name}"

        except Exception as e:
            had_exception = True
            self.ui.write_debug(f"Araç hatası: {name} ({type(e).__name__})")
            result = "Hata: Komut çalıştırılamadı."
            self.ui.write_log(f"SYS: {name} komutu çalıştırılamadı.")

        tool_failed = self._result_looks_like_error(result)
        if tool_failed:
            if not had_exception:
                self.ui.write_debug(f"Araç işlemi sonuçlanmadı: {name}")
        elif self._should_play_success_sfx(name, args, result):
            self.ui.play_success_sfx()

        if not self.ui.muted:
            self.ui.set_state("LISTENING")


        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result}
        )

    async def _send_realtime(self):
        sent_chunks = 0
        while True:
            try:
                async with asyncio.timeout(10):
                    audio_data = await self.out_queue.get()
            except TimeoutError:
                self._recent_audio.clear()
                if self.ui.local_only:
                    return
                if getattr(self, "_typed_done", None):
                    continue
                await self.session.send_realtime_input(
                    audio=types.Blob(data=bytes(1024),mime_type=SEND_AUDIO_MIME_TYPE))
                continue
            if (not audio_data or getattr(self, "_typed_done", None) or getattr(self.ui, "local_only", False)
                    or getattr(self.ui, "muted", False) or getattr(self, "_paused", False)):
                self._recent_audio.clear()
                continue
            # Server VAD has no explicit start/end markers. Retain at most 3 s
            # of the current turn in RAM, solely for Turkish exit verification.
            self._recent_audio.extend(audio_data)
            del self._recent_audio[:-3 * SEND_SAMPLE_RATE * 2]
            await self.session.send_realtime_input(
                audio=types.Blob(
                    data=audio_data,
                    mime_type=SEND_AUDIO_MIME_TYPE,
                )
            )
            sent_chunks += 1
            if sent_chunks == 1:
                self.ui.write_log("SYS: Mikrofon ses akışı canlı oturuma gönderildi.")
            if sent_chunks == 1 or sent_chunks % 250 == 0:
                self.ui.write_debug(
                    f"Mikrofon akışı canlı oturuma gönderildi: {sent_chunks} paket"
                )

    async def _listen_audio(self):
        print("[DEX] Microphone started")
        opened_device_id = self._selected_input_device_id
        opened_device = self._selected_input_device
        stream = await self._open_input_stream(opened_device)
        capture_frame_count = _capture_frame_count(self._capture_rate)
        monitored_chunks = 0
        window_peak = 0
        quiet_windows = 0
        gain = MicrophoneGain()
        try:
            while True:
                requested_device = self._selected_input_device
                if requested_device.identifier != opened_device_id:
                    stream.close()
                    stream = await self._open_input_stream(requested_device)
                    opened_device = requested_device
                    opened_device_id = requested_device.identifier
                    capture_frame_count = _capture_frame_count(self._capture_rate)
                    gain = MicrophoneGain()
                    monitored_chunks = window_peak = quiet_windows = 0
                    self._microphone_signal_seen = False
                    self.ui.write_log("SYS: Yeni mikrofon akışı etkin.")
                data = await asyncio.to_thread(
                    stream.read, capture_frame_count, exception_on_overflow=False)
                if self.wake_listener:
                    self.wake_listener.process_audio(data)
                if not self.ui.muted and not self._paused and not getattr(self, "_typed_done", None):
                    live_audio = convert_pcm16_to_live_rate(
                        data,
                        self._capture_rate,
                        self._capture_channels,
                        SEND_SAMPLE_RATE,
                    )
                    live_audio, chunk_peak = gain.process(live_audio)
                    self.ui.microphone_peak = max(chunk_peak, int(getattr(self.ui, "microphone_peak", 0) * 0.82))
                    if getattr(self, "playing", False) or getattr(self, "local_busy", False):
                        continue
                    window_peak = max(window_peak, chunk_peak)
                    monitored_chunks += 1
                    if live_audio:
                        queue = self.out_queue
                        if queue.full():
                            queue.get_nowait()
                        queue.put_nowait(live_audio)
                    if monitored_chunks == 125:
                        quiet_windows = quiet_windows + 1 if window_peak <= 2 else 0
                        if window_peak >= 160:
                            self._microphone_signal_seen = True
                        if quiet_windows == 6 and not getattr(self, "_microphone_signal_seen", False):
                            self._warn_microphone_once(
                                "SYS: Mikrofon sinyali yok. Kulaklıktaki sessiz tuşunu "
                                "ve Ayarlar bölümündeki mikrofon seçimini kontrol edin."
                            )
                        monitored_chunks = window_peak = 0
        except OSError:
            self._retry_native_input = opened_device_id
            raise
        finally:
            stream.close()

    @staticmethod
    def _caption(parts):
        return re.sub(r"(?:<noise>|\[noise\]|\[gürültü\]|<silence>)[.!]?", " ",
                      "".join(parts), flags=re.IGNORECASE).strip()

    async def _verify_exit(self, caption, command):
        if is_dex_shutdown(caption):
            return caption
        if ambiguous_caption(caption) and (caption or self._recent_audio):
            if is_dex_shutdown(command) and normalize_command(command).startswith("dex"):
                return command
        if self._recent_audio and (ambiguous_caption(caption) or may_recheck_audio(caption)):
            try:
                if await asyncio.to_thread(confirm_voice_shutdown, bytes(self._recent_audio)):
                    return "Dex kapan"
            except Exception:
                self.ui.write_debug("Yerel kapatma doğrulaması kullanılamadı.")
        self.ui.write_log("SYS: Kapatma isteği net duyulmadı. ‘Dex kendini kapat’ diyebilirsin.")
        return caption

    async def _safe_tool_response(self, fc):
        # A local tool failure must not tear down the WebSocket task group.
        try:
            result = await self._execute_tool(fc)
            result.model_dump_json()
            return result
        except Exception as exc:
            self.ui.write_debug(f"Araç çalıştırılamadı: {fc.name} ({type(exc).__name__})")
            self.ui.write_log(f"SYS: {fc.name} komutu tamamlanamadı. Sesli sohbet açık.")
            return types.FunctionResponse(id=fc.id, name=fc.name, response={"result": "Komut tamamlanamadı."})

    async def _receive_audio(self):
        print("[DEX] Live receiver started")
        try:
            while True:
                input_text = []
                model_text = []
                output_transcription = []
                suppress_response = False
                tool_requested = False
                exit_request = None
                turn_interrupted = False
                audio_received = False
                received = False
                async for response in self.session.receive():
                    received = True
                    sc = getattr(response, "server_content", None)
                    typed = getattr(self, "_typed_done", None)
                    if sc and sc.turn_complete and typed is not None:
                        typed.set()
                    if getattr(self, "_paused", False) or getattr(self.ui, "local_only", False):
                        self._recent_audio.clear()
                        continue
                    interrupted_event = bool(
                        sc and getattr(sc, "interrupted", False)
                    )
                    if sc:
                        if interrupted_event:
                            if hasattr(self, "playback"):
                                self._stop_output()
                            turn_interrupted = True
                            self._recent_audio.clear()
                            model_text.clear()
                            output_transcription.clear()

                        if (
                            not suppress_response
                            and not interrupted_event
                            and getattr(sc, "output_transcription", None)
                        ):
                            raw_txt = str(sc.output_transcription.text or "").strip()
                            if raw_txt:
                                txt, _ = self._clean_transcript_text(raw_txt)
                                if txt:
                                    if not output_transcription:
                                        self.ui.set_state("THINKING")
                                    output_transcription.append(txt)

                        if getattr(sc, "input_transcription", None) and typed is None:
                            txt = str(sc.input_transcription.text or "").strip()
                            if txt:
                                input_text.append(str(sc.input_transcription.text))
                                self._last_user_text = self._caption(input_text)
                                self.ui.mark_user_activity(True)
                                self.ui.set_state("THINKING")

                        model_turn = getattr(sc, "model_turn", None)
                        if model_turn and model_turn.parts and not interrupted_event:
                            for part in model_turn.parts:
                                blob = getattr(part, "inline_data", None)
                                if (blob and blob.data and not suppress_response
                                        and not self._paused and not self.ui.local_only
                                        and str(blob.mime_type).startswith("audio/pcm")):
                                    audio_received = True
                                    self.playback.put_nowait((self.epoch, 24000, blob.data))
                            model_text.extend(
                                part.text.strip()
                                for part in model_turn.parts
                                if getattr(part, "text", None) and not getattr(part, "thought", False)
                            )
                        elif not interrupted_event:
                            response_text = getattr(response, "text", None)
                            if response_text:
                                model_text.append(str(response_text).strip())

                    tool_call = getattr(response, "tool_call", None)
                    calls = getattr(tool_call, "function_calls", None) or ()
                    if calls:
                        tool_requested = True
                        for fc in calls:
                            if fc.name == "shutdown_dex":
                                exit_request = (fc.args or {}).get("spoken_command", "")

                    if sc and sc.turn_complete:
                        full_in = self._caption(input_text)
                        noise = bool(input_text) and not full_in
                        if exit_request is not None and not (typed or noise or turn_interrupted or self.ui.muted):
                            full_in = await self._verify_exit(full_in, exit_request)
                        self._recent_audio.clear()
                        if full_in and not turn_interrupted and not self._paused and not self.ui.local_only:
                            self._last_user_text = full_in
                            if self._handle_local_command(full_in):
                                suppress_response = True
                            self.ui.write_log(f"Siz: {full_in}")

                        full_out = " ".join(model_text).strip()
                        if not full_out:
                            full_out = " ".join(output_transcription).strip()

                        if suppress_response:
                            self.ui.set_state("LISTENING")
                        elif full_out:
                            self.ui.write_log(f"Dex: {full_out}")
                            if not audio_received and not turn_interrupted and hasattr(self, "playback"):
                                await self._speak_local(full_out, self.epoch)
                            self.ui.set_state("LISTENING")
                        elif audio_received or turn_interrupted or noise:
                            self.ui.set_state("LISTENING")
                        elif not tool_requested:
                            if full_in or typed is not None:
                                self.ui.write_log("SYS: Gemini yanıt vermedi. Bağlantı açık, komutu tekrarlayabilirsin.")
                            self.ui.set_state("LISTENING")

                    if calls:
                        replies = []
                        for fc in calls:
                            if suppress_response or turn_interrupted or (input_text and not self._caption(input_text)):
                                reply = types.FunctionResponse(id=fc.id, name=fc.name, response={"result": "İşlem atlandı."})
                            else:
                                reply = await self._safe_tool_response(fc)
                            replies.append(reply)
                        await self.session.send_tool_response(function_responses=replies)
                if not received:
                    raise ConnectionError("Gemini oturumu kapandı.")

        except Exception as e:
            self.ui.write_debug(f"Canlı oturum: {explain_error(e)}")
            raise

    async def _prayer_notification_checker(self):
        from actions.prayer_alert import PrayerAlerts
        alerts = PrayerAlerts()
        while True:
            try:
                online = self.session is not None and not self.ui.local_only
                alert = await asyncio.to_thread(alerts.check, online, self._paused)
                if alert:
                    self.ui.show_prayer_notification(*alert)
            except Exception as exc:
                self.ui.write_debug(f"Namaz bildirimi. {explain_error(exc)}")
                await asyncio.sleep(55)
            await asyncio.sleep(5)

    async def run(self):
        await self._start_runtime(pya, FORMAT, LIVE_MODEL)


def main():
    from onboarding import welcome
    if not welcome():
        return
    if os.environ.get("TERM_PROGRAM") == "vscode":
        print("[DEX] VS Code icinden baslatildi.")

    input_devices = []
    enumeration_error = None
    try:
        if get_pyaudio() is None:
            raise OSError("Windows ses sistemi kullanılamıyor.")
        input_devices = list_audio_input_devices(
            pya, SEND_SAMPLE_RATE, CHANNELS, FORMAT
        )
    except (OSError, ValueError) as error:
        enumeration_error = f"Mikrofon aygıtları listelenemedi: {error}"
    input_devices_by_id = {device.identifier: device for device in input_devices}
    settings_error = None
    try:
        selected_input_id = load_selected_audio_input()
    except (OSError, ValueError) as error:
        selected_input_id = None
        settings_error = f"Mikrofon ayarı okunamadı: {error}"
    if selected_input_id not in input_devices_by_id:
        if selected_input_id:
            settings_error = (
                f"Kaydedilmiş mikrofon bulunamadı ({selected_input_id}); "
                "Windows varsayılanı kullanılacak."
            )
        selected_input_id = DEFAULT_INPUT_DEVICE_ID

    ui = DexUI()
    import updates
    from update_ui import UpdateCenter
    ui.updates = UpdateCenter(ui, updates)
    ui.set_microphone_options(
        [(device.identifier, device.label) for device in input_devices],
        selected_input_id,
    )
    if settings_error:
        ui.write_log(f"ERR: {settings_error}")
    if enumeration_error:
        ui.write_log(f"ERR: {enumeration_error}")

    live_instance = {}

    def on_microphone_change(identifier: str):
        try:
            save_selected_audio_input(identifier)
        except OSError as error:
            ui.write_log(f"ERR: Mikrofon seçimi kaydedilemedi: {error}")
        live = live_instance.get("live")
        if live is not None:
            live.select_input_device(identifier)

    ui.on_microphone_change = on_microphone_change
    wake_listener = WakeGestureListener(on_wake=ui.wake_up)
    wake_listener.start()

    def runner():
        dex = DexLive(ui, input_devices, wake_listener)
        live_instance["live"] = dex
        try:
            asyncio.run(dex.run())
        except KeyboardInterrupt:
            print("\n🔴 Kapatılıyor...")
        except Exception as exc:
            ui.write_log(f"ERR: Ses hizmeti durdu. {explain_error(exc)}")

    ui.root.after(0, lambda: threading.Thread(target=runner, daemon=True).start())

    ui.root.mainloop()


def check_voice():
    """Offline smoke test for the installed DLLs, models and sound devices."""
    import json
    from actions.local_assistant import recognizer, synthesize, LocalChat
    report = {}
    def check(name, test):
        try:
            report[name] = test()
        except Exception as exc:
            report[name] = explain_error(exc)
        (APP_DIR / "voice-check.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    def roundtrip():
        rec = recognizer()
        for rate, pcm in synthesize("Merhaba, saat kaç?"):
            rec.AcceptWaveform(convert_pcm16_to_live_rate(pcm, rate, 1, SEND_SAMPLE_RATE))
        return json.loads(rec.FinalResult())["text"]
    def speaker():
        stream = pya.open(format=FORMAT, channels=1, rate=24000, output=True)
        try:
            stream.write(bytes(4800))
            return True
        finally:
            stream.close()
    check("output", speaker)
    check("inputs", lambda: len(list_audio_input_devices(pya, SEND_SAMPLE_RATE, CHANNELS, FORMAT)))
    check("speech", roundtrip)
    check("chat", lambda: LocalChat().ask("Türkiye'nin başkenti neresidir?"))


async def check_live():
    """Check the packaged transport without user audio, memory or tool access."""
    if get_app_config_value("local_only", False):
        return "Yerel mod etkin."
    if not get_api_key():
        return "Gemini anahtarı eksik."
    try:
        async with asyncio.timeout(25), genai.Client(api_key=get_api_key()).aio as client:
            config = types.LiveConnectConfig(
                response_modalities=["AUDIO"],
                system_instruction="Say Merhaba in Turkish, nothing else."
            )
            async with client.live.connect(model=LIVE_MODEL, config=config) as session:
                await session.send_realtime_input(text="Merhaba")
                async for message in session.receive():
                    turn = getattr(message.server_content, "model_turn", None)
                    if turn and any(p.inline_data and p.inline_data.data for p in turn.parts):
                        return "Gemini Live OK"
        return "Ses alınamadı."
    except Exception as exc:
        return explain_error(exc)


async def check_conversation():
    """Check a typed tool call and two synthetic voice turns without reading the microphone."""
    from actions.local_assistant import synthesize
    from types import SimpleNamespace
    if get_app_config_value("local_only", False) or not get_api_key():
        return "Çevrimiçi mod kapalı."
    def ignore(*args, **kwargs):
        pass
    ui = SimpleNamespace(muted=False, local_only=False, write_log=ignore,
                         write_debug=ignore, mark_user_activity=ignore,
                         set_online=ignore, set_state=ignore, focus_panel=ignore)

    class TestLive(DexLive):
        def _build_config(self):
            cfg = super()._build_config()
            cfg.system_instruction = "Saat sorusuna sys_info ile bak. Tüm yanıtlarda tek kısa Türkçe cümle söyle."
            cfg.tools = [{"function_declarations": [d for d in TOOL_DECLARATIONS if d["name"] == "sys_info"]}]
            return cfg

        async def _execute_tool(self, fc):
            if fc.name != "sys_info" or (fc.args or {}).get("query") not in ("time", "saat"):
                return types.FunctionResponse(id=fc.id, name=fc.name, response={"result": "Test"})
            return await super()._execute_tool(fc)

        def _handle_local_command(self, text, **kwargs):
            return False

    live = TestLive(ui)
    cloud = asyncio.create_task(live._cloud(get_api_key(), LIVE_MODEL))
    speaker = asyncio.create_task(live._speaker(pya, FORMAT))
    sizes = []
    try:
        async with asyncio.timeout(55):
            while live.session is None:
                if cloud.done():
                    await cloud
                    raise ConnectionError("Oturum kurulamadı.")
                await asyncio.sleep(0.05)
            await live._send_text(live.session, "Saat kaç? sys_info aracını time ile kullan.")
            while not live.played_bytes or live.playing or not live.playback.empty():
                if cloud.done():
                    await cloud
                    raise ConnectionError("İlk komutta bağlantı kesildi.")
                if speaker.done():
                    await speaker
                await asyncio.sleep(.05)
            sizes.append(live.played_bytes)
            for prompt in ("Merhaba, bana merhaba der misin?", "İki artı iki kaç eder?"):
                before = live.played_bytes
                chunks = await asyncio.to_thread(lambda: list(synthesize(prompt)))
                for rate, pcm in chunks:
                    data = convert_pcm16_to_live_rate(pcm, rate, 1)
                    for i in range(0, len(data), 1280):
                        if cloud.done():
                            await cloud
                        await live.out_queue.put(data[i:i+1280])
                        await asyncio.sleep(0.04)
                while live.played_bytes == before or live.playing or not live.playback.empty():
                    if cloud.done():
                        await cloud
                    if speaker.done():
                        await speaker
                    await live.out_queue.put(bytes(1280))
                    await asyncio.sleep(0.04)
                await asyncio.sleep(1)
                sizes.append(live.played_bytes - before)
            if cloud.done():
                await cloud
                raise ConnectionError("Oturum kapandı.")
            return f"Gemini Live OK, PCM bytes per turn: {sizes}"
    except Exception as exc:
        return explain_error(exc)
    finally:
        cloud.cancel()
        speaker.cancel()
        await asyncio.gather(cloud, speaker, return_exceptions=True)


if __name__ == "__main__":
    if "--install-voice" in sys.argv:
        from setup_models import install
        try:
            install()
        except Exception:
            sys.exit(2)
    elif "--self-test" in sys.argv:
        from app_config import protect, reveal
        from actions.local_assistant import speech_model
        assert reveal(protect("test")) == "test"
        assert (APP_DIR / "core/prompt.txt").is_file()
        speech_model()
    elif "--check-conversation" in sys.argv:
        (APP_DIR / "conversation-check.txt").write_text(asyncio.run(check_conversation()), encoding="utf-8")
    elif "--check-voice" in sys.argv:
        check_voice()
    elif "--check-live" in sys.argv:
        (APP_DIR / "live-check.txt").write_text(asyncio.run(check_live()), encoding="utf-8")
    else:
        main()
