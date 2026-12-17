"""
Ekran görüntüsü analizi — Windows için mss + ctypes kullanır.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import re
import io
import mimetypes
import tempfile
from pathlib import Path

from google import genai
from google.genai import errors, types
from PIL import Image, ImageStat

from app_config import get_app_config_value

try:
    import mss
    import mss.tools
    HAS_MSS = True
except ImportError:
    HAS_MSS = False


VISION_MODELS = (
    "models/gemini-3.8-flash",
    "models/gemini-2.5-flash-lite",
    "models/gemini-2.5-flash",
)
VISION_MAX_DIMENSION = 1800
VISION_MAX_INLINE_BYTES = 5_500_000


def _get_active_window_title() -> str:
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def active_bounds():
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    hwnd = user.GetForegroundWindow()
    rect = wintypes.RECT()
    if not hwnd or not user.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        raise RuntimeError("Aktif pencere bulunamadı.")
    x, y, w, h = (user.GetSystemMetrics(n) for n in (76, 77, 78, 79))
    left, top = max(x, rect.left), max(y, rect.top)
    width = min(x + w, rect.right) - left
    height = min(y + h, rect.bottom) - top
    if width <= 0 or height <= 0:
        raise RuntimeError("Aktif pencere görünmüyor.")
    return hwnd, (left, top, width, height)


def capture_question():
    with mss.mss() as sct:
        hwnd, bounds = active_bounds()
        region = dict(zip(("left", "top", "width", "height"), bounds))
        shot = sct.grab(region)
        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    return hwnd, bounds, image


class ScreenAnswer(str):
    """Keep the exact question frame for local OCR, outside the chat text."""
    def __new__(cls, text, hwnd, bounds, image):
        obj = super().__new__(cls, text)
        obj.hwnd, obj.bounds, obj.image = hwnd, bounds, image
        obj.point = None
        match = re.search(r"(?i)CURSOR_POINT\s*[:*\x60 ]+\[?\s*(\d{1,4})\s*[,;]\s*(\d{1,4})", text)
        if match:
            x, y = map(int, match.groups())
            left, top, width, height = bounds
            if 0 < x < 1000 and 0 < y < 1000:
                obj.point = (left + round((width - 1)*x/1000),
                             top + round((height - 1)*y/1000))
        return obj


def _image_looks_blank(image_path: Path) -> bool:
    try:
        with Image.open(image_path) as img:
            sample = img.convert("RGB")
            stat = ImageStat.Stat(sample)
            means = stat.mean
            extrema = stat.extrema
            max_seen = max(channel[1] for channel in extrema)
            mean_total = sum(means) / max(1, len(means))
            return max_seen <= 8 or mean_total <= 3
    except Exception:
        return False


def _build_image_part(image_path: Path) -> types.Part:
    mime_type, _ = mimetypes.guess_type(str(image_path))
    if not mime_type:
        mime_type = "image/png"

    try:
        with Image.open(image_path) as img:
            work = img.copy()
        if work.mode not in {"RGB", "L"}:
            work = work.convert("RGB")

        if max(work.size) > VISION_MAX_DIMENSION:
            work.thumbnail((VISION_MAX_DIMENSION, VISION_MAX_DIMENSION), Image.Resampling.LANCZOS)

        png_buffer = io.BytesIO()
        work.save(png_buffer, format="PNG", optimize=True)
        png_bytes = png_buffer.getvalue()
        if len(png_bytes) <= VISION_MAX_INLINE_BYTES:
            return types.Part.from_bytes(data=png_bytes, mime_type="image/png")

        jpg_buffer = io.BytesIO()
        rgb = work.convert("RGB") if work.mode != "RGB" else work
        rgb.save(jpg_buffer, format="JPEG", quality=88, optimize=True)
        return types.Part.from_bytes(data=jpg_buffer.getvalue(), mime_type="image/jpeg")
    except Exception:
        return types.Part.from_bytes(
            data=image_path.read_bytes(),
            mime_type=mime_type,
        )


def _vision_prompt(query: str, window_title: str) -> str:
    label = window_title or "aktif pencere"
    user_query = (query or "Ekranda ne var?").strip()
    return (
        "Sen Windows üzerinde Dex için ekran analizi yapan bir görüntü yorumlayıcısısın.\n"
        "Aşağıdaki ekran görüntüsü aktif pencereye aittir.\n"
        f"Pencere başlığı: {label}\n\n"
        "Görevlerin:\n"
        "1. Bu çağrının yalnızca mevcut kullanıcı sorusuna yönelik olduğunu unutma. Önceki soruları veya önceki analizleri kullanma.\n"
        "2. Ekrandaki nesneleri ve metinleri hızlıca özetle, ama asıl odak sorunun cevabı olsun.\n"
        "3. Kullanıcı sorusunu bu görüntüye göre doğrudan cevapla.\n"
        "4. Eğer ekrandaki soru matematik ise sonucu açıkça ver.\n"
        "5. Uydurma yapma. Emin olmadığın kısımlarda bunu söyle.\n\n"
        f"Kullanıcı sorusu: {user_query}\n\n"
        "Yanıtı Türkçe ver. Kısa ve net cevapla."
    )


def _extract_response_text(response) -> str:
    text = str(getattr(response, "text", "") or "").strip()
    if text:
        return text

    candidates = getattr(response, "candidates", None) or []
    chunks: list[str] = []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            part_text = str(getattr(part, "text", "") or "").strip()
            if part_text:
                chunks.append(part_text)
    return "\n".join(chunk for chunk in chunks if chunk).strip()


def _is_transient_vision_error(exc: Exception) -> bool:
    if isinstance(exc, (errors.ServerError, TimeoutError)):
        return True
    message = str(exc or "").lower()
    transient_markers = (
        "503", "429", "deadline", "timed out", "timeout",
        "unavailable", "service unavailable", "internal error",
        "busy", "overloaded", "resource exhausted", "try again later",
        "backend error", "connection reset",
    )
    return any(marker in message for marker in transient_markers)


def _is_model_unavailable_error(exc: Exception) -> bool:
    message = str(exc or "").lower()
    return (
        "404" in message
        or "not_found" in message
        or "model not found" in message
        or "no longer available" in message
        or "unsupported model" in message
    )


def _is_quota_vision_error(exc: Exception) -> bool:
    message = str(exc or "").lower()
    quota_markers = (
        "quota", "rate limit", "resource exhausted",
        "too many requests", "quota exceeded", "limit exceeded", "billing",
    )
    return any(marker in message for marker in quota_markers)


def _friendly_vision_error(exc: Exception) -> str:
    if _is_quota_vision_error(exc):
        return "Gemini vision isteği kota veya hız limitine takıldı. Biraz bekleyip tekrar dene ya da API planını kontrol et."
    if _is_transient_vision_error(exc):
        return "Gemini vision servisi şu anda yoğun veya geçici olarak ulaşılamıyor. Biraz sonra tekrar dene."
    return f"Gemini vision isteği başarısız oldu: {exc}"


def _analyze_with_gemini(query: str, image_path: Path, window_title: str) -> str:
    api_key = str(get_app_config_value("gemini_api_key", "") or "").strip()
    if not api_key:
        return "Gemini API anahtarı eksik olduğu için ekran analizi yapılamadı."

    prompt = _vision_prompt(query, window_title)
    # One bounded attempt per model. SDK retries would block the cursor on a busy model.
    options = types.HttpOptions(timeout=15000, retry_options=types.HttpRetryOptions(attempts=1))
    image_part = _build_image_part(image_path)
    last_error: Exception | None = None
    with genai.Client(api_key=api_key, http_options=options) as client:
        for model_name in VISION_MODELS:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[types.Part.from_text(text=prompt), image_part],
                    config=types.GenerateContentConfig(temperature=0.0),
                )
                merged = _extract_response_text(response)
                if merged:
                    return merged
                last_error = RuntimeError("Gemini geçerli bir ekran analizi metni döndürmedi.")
            except Exception as exc:
                last_error = exc
                if _is_transient_vision_error(exc) or _is_model_unavailable_error(exc):
                    continue
                raise RuntimeError(_friendly_vision_error(exc)) from exc

    assert last_error is not None
    raise RuntimeError(_friendly_vision_error(last_error))


def solve_screen_question(question: str = "Ekrandaki soruyu çöz", target: str = "active_window") -> str:
    query_text = (str(question or "").strip() or "Ekrandaki soruyu çöz")
    query_text = (
        "Önce görüntüde gerçekten bir soru olup olmadığını doğrula; soru yoksa çözüm uydurma. "
        "Soru varsa metni, formülleri ve varsa bütün şıkları dikkatle oku; soruyu çöz ve bulduğun sonucu görünen şıklarla karşılaştır. "
        "Önceki soruları unut ve yalnızca bu ekran görüntüsündeki soruya odaklan. "
        f"Soru: {query_text}\n\n"
        "Yanıtın sonunda tek satırda CURSOR_TARGET alanı ver. Çoktan seçmeli soruda doğru şıkkın harfini ve görünen değerini birlikte, aynen yaz "
        "(ör. CURSOR_TARGET: D) 20); imleç şık değerinin üstüne gidecektir. "
        "Açık uçlu matematik sorusunda doğru sonuç ekranda görünüyorsa OCR'nin okuyacağı düz biçimde yaz "
        "(ör. LaTeX \\frac{16}{3} yerine CURSOR_TARGET: 16/3). "
        "Soru yoksa veya doğru cevap/şık görüntüde görünmüyorsa CURSOR_TARGET: NONE yaz. "
        "Görüntüde olmayan hedef uydurma ve açıklama metnindeki cevap değerini hedef olarak kullanma."
    )
    query_text += (
        "\nCURSOR_TARGET satırından sonra CURSOR_POINT: x,y satırını ekle. "
        "Doğru şıkta cevap metninin merkezini işaretle. İlk sayı soldan sağa x, "
        "ikinci sayı yukarıdan aşağıya y. Görüntünün sol üstü 0,0, sağ altı 1000,1000. "
        "Hedef görüntüde yoksa CURSOR_POINT: NONE yaz."
    )
    return analyze_screen(query_text, target, locate=True)


def analyze_screen(query: str, target: str = "active_window", *, locate=False) -> str:
    if not HAS_MSS:
        return (
            "Ekran analizi için 'mss' kütüphanesi gerekiyor. "
            "Terminalde şunu çalıştır: pip install mss"
        )

    try:
        hwnd, bounds, image = capture_question()
        window_title = _get_active_window_title()
    except Exception as exc:
        return f"Ekran görüntüsü alınamadı: {exc}"

    with tempfile.TemporaryDirectory(prefix="dex-screen-") as directory:
        image_path = Path(directory) / "screen.png"
        try:
            image.save(image_path)
        except OSError as exc:
            return f"Ekran görüntüsü kaydedilemedi: {exc}"
        if not image_path.exists():
            return "Ekran görüntüsü dosyası bulunamadı. Tekrar dene."
        if image_path.stat().st_size <= 0:
            return "Ekran görüntüsü boş geldi."
        if _image_looks_blank(image_path):
            return "Ekran görüntüsü siyah veya boş görünüyor."

        try:
            analysis = _analyze_with_gemini(query, image_path, window_title)
        except Exception as exc:
            prefix = window_title.strip()
            if prefix:
                return f"Ekran görüntüsü alındı ({prefix}) ama analiz tamamlanamadı: {exc}"
            return f"Ekran görüntüsü alındı ama analiz tamamlanamadı: {exc}"

        text = f"[Aktif pencere: {window_title}]\n{analysis}" if window_title else analysis
        return ScreenAnswer(text, hwnd, bounds, image) if locate else text
