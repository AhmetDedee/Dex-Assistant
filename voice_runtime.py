"""One microphone, mutually exclusive local and cloud consumers."""
import asyncio
import contextlib
import re
import time

from google import genai

from actions.local_assistant import LocalChat, recognizer, synthesize, transcribe
from app_config import clean_gemini_key, get_app_config_value
from audio_input import convert_pcm16_to_live_rate


def cause(exc):
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return exc


def free_tier_unavailable(exc):
    message = " ".join(str(cause(exc)).lower().split())
    return ("free tier is not available" in message or "free tier is unavailable" in message
            or "billing must be enabled" in message)


def model_unavailable(exc):
    msg = str(cause(exc)).lower()
    if free_tier_unavailable(exc) or any(x in msg for x in ("403", "401", "429", "permission", "quota", "api key", "location")):
        return False
    return "model" in msg and any(t in msg for t in ("not found", "not supported", "not available", "404", "does not exist"))


def explain_error(exc):
    exc = cause(exc)
    text = str(exc).lower()
    if free_tier_unavailable(exc):
        return ("Google bu projeye ücretsiz Gemini erişimi vermiyor. AI Studio’da proje erişimini "
                "kontrol et. Erişim sağlandığında API ayarlarını yeniden kaydet.")
    if "client inactivity" in text:
        return "Oturum boşta kaldığı için kapandı."
    if "quota" in text or "429" in text or "resource_exhausted" in text:
        return "Gemini kotası veya hız sınırı doldu. AI Studio’da proje kotasını kontrol et."
    if any(x in text for x in ("api_key_invalid", "api key not valid", "api key expired", "401")):
        return "Gemini anahtarı kabul edilmedi. AI Studio anahtarını yeniden kaydet."
    if "location is not supported" in text:
        return "Gemini Live bu konumda kullanılamıyor."
    if "403" in text or "permission_denied" in text or "permission denied" in text:
        return "Gemini erişimi reddedildi. Projenin Live erişimini ve anahtar kısıtlarını kontrol et."
    if model_unavailable(exc):
        return "Bu projede uyumlu Gemini Live modeli bulunamadı."
    if isinstance(exc, TimeoutError):
        return "Bağlantı zaman aşımına uğradı. Ağ ve WebSocket erişimini kontrol et."
    if "certificate" in text or "ssl:" in text:
        return "Güvenli bağlantı doğrulanamadı. Sistem saatini ve ağ sertifikalarını kontrol et."
    if "getaddrinfo" in text or "name resolution" in text:
        return "Sunucu adresi çözülemedi. İnternet ve DNS bağlantısını kontrol et."
    if "1008" in text:
        return "Gemini oturumu reddedildi (1008). Live erişimini ve anahtar kısıtlarını kontrol et."
    if any(code in text for code in ("500","502","503","1011","1006")):
        return "Gemini bağlantısı geçici olarak kesildi."
    if "api" in type(exc).__name__.lower() or any(x in text for x in ("key", "aiza", "token", "authorization")):
        return "Gemini isteği reddedildi. Proje erişimini kontrol et."
    return f"{type(exc).__name__}: {str(exc)[:160]}"


def open_output(audio, fmt, hz):
    if audio is None:
        raise OSError("Windows ses çıkışı bulunamadı.")
    try:
        return audio.open(format=fmt, channels=1, rate=hz, output=True), hz, 1
    except (OSError, ValueError):
        device = audio.get_default_output_device_info()
        native = round(device["defaultSampleRate"])
        channels = min(2, int(device["maxOutputChannels"]))
        try:
            stream = audio.open(format=fmt, channels=channels, rate=native, output=True)
            return stream, native, channels
        except (OSError, ValueError):
            from audio_input import matching_endpoints
            for index, info in matching_endpoints(audio, device, "maxOutputChannels"):
                native = round(info["defaultSampleRate"])
                channels = min(2, int(info["maxOutputChannels"]))
                try:
                    stream = audio.open(format=fmt, channels=channels, rate=native,
                                        output=True, output_device_index=index)
                    return stream, native, channels
                except (OSError, ValueError):
                    continue
            raise


def output_pcm(data, hz, native, channels):
    if native != hz:
        data = convert_pcm16_to_live_rate(data, hz, 1, native)
    if channels == 2:
        from array import array
        samples = array("h", data)
        stereo = array("h", [0]) * (2 * len(samples))
        stereo[::2] = stereo[1::2] = samples
        data = stereo.tobytes()
    return data


class VoiceRuntime:
    def _init_runtime(self):
        self._recent_audio = bytearray()
        self.gemini_blocked = False
        self.chat = LocalChat()
        self.playback = asyncio.Queue()
        self.local_lines = asyncio.Queue(maxsize=5)
        self.local_audio = asyncio.Queue(maxsize=40)
        self.out_queue = self.local_audio
        self.reconfigure = asyncio.Event()
        self.local_busy = False
        self.playing = False
        self.played_bytes = 0
        self.ui.on_speaker_test = self._test_speaker
        self.epoch = 0
        self.ui.on_mode_change = self._restart_connection
        self.ui.on_voice_change = lambda _: self._restart_connection()

    def _test_speaker(self):
        if self._loop and not self._paused and not self.playing:
            asyncio.run_coroutine_threadsafe(
                self._speak_local("Merhaba, ben Dex. Bu bir hoparlör testi.", self.epoch), self._loop
            )

    def _restart_connection(self):
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self.reconfigure.set)

    def _stop_output(self):
        self.epoch += 1
        while not self.playback.empty():
            self.playback.get_nowait()

    async def _speaker(self, audio, fmt):
        stream = None
        rate = None
        warned = False
        try:
            while True:
                generation, hz, data = await self.playback.get()
                if generation != self.epoch or self._paused:
                    continue
                self.playing = True
                try:
                    if not stream or rate != hz:
                        if stream:
                            stream.close()
                            stream = None
                        stream, native, channels = await asyncio.to_thread(open_output, audio, fmt, hz)
                        rate = hz
                    data = output_pcm(data, hz, native, channels)
                    self.ui.set_state("SPEAKING")
                    for i in range(0, len(data), 4096):
                        if generation != self.epoch or self._paused:
                            break
                        block = data[i:i+4096]
                        await asyncio.to_thread(stream.write, block)
                        self.played_bytes += len(block)
                        warned = False
                except Exception as exc:
                    if not warned:
                        self.ui.write_log("SYS: Hoparlör açılamadı. Windows ses çıkışını kontrol et. Yazılı yanıtlar açık.")
                        self.ui.write_debug(f"Ses çıkışı: {explain_error(exc)}")
                        warned = True
                    self._stop_output()
                    if stream:
                        with contextlib.suppress(Exception):
                            stream.close()
                        stream = None
                finally:
                    if self.playback.empty():
                        await asyncio.sleep(0.12)
                        if self.playback.empty():
                            self.playing = False
                            if not self._paused:
                                self.ui.set_state("LISTENING")
        finally:
            if stream:
                stream.close()

    def _warn_microphone_once(self, message):
        if not getattr(self, "_microphone_warned", False):
            self._microphone_warned = True
            self.ui.write_log(message)

    async def _microphone(self):
        while True:
            try:
                await self._listen_audio()
            except Exception as exc:
                self._warn_microphone_once(f"SYS: Mikrofon açılamadı. Yazılı sohbet açık. {explain_error(exc)}")
                await asyncio.sleep(3)

    def _queue_local(self, text):
        if self.local_lines.full():
            self.ui.write_log("SYS: Önceki yerel isteklerin bitmesini bekleyin.")
        else:
            self.local_lines.put_nowait((self.epoch, text))

    async def _recognize(self):
        engine = None
        generation = -1
        warned = False
        while True:
            pcm = await self.local_audio.get()
            if self.session or self._paused or self.ui.muted or self.local_busy or self.playing:
                engine = None
                continue
            try:
                if engine is None or generation != self.epoch:
                    generation = self.epoch
                    engine = await asyncio.to_thread(recognizer)
                text = await asyncio.to_thread(transcribe, engine, pcm)
                warned = False
                if text and generation == self.epoch and not self._paused and not self.ui.muted and not self.session:
                    self.ui.mark_user_activity(True)
                    self.ui.write_log(f"Siz: {text}")
                    if not self._handle_local_command(text, offline_voice=True):
                        self._queue_local(text)
            except Exception as exc:
                if not warned:
                    self.ui.write_log("SYS: Türkçe dinleme modeli açılamadı. Yazılı sohbet açık. Dex kurulumunu yeniden çalıştır.")
                    self.ui.write_debug(f"Yerel ses: {explain_error(exc)}")
                    warned = True
                engine = None
                await asyncio.sleep(60)
                while not self.local_audio.empty():
                    self.local_audio.get_nowait()

    async def _speak_local(self, text, generation):
        try:
            for hz, audio in await asyncio.to_thread(lambda: list(synthesize(text))):
                if generation == self.epoch and not self._paused:
                    self.playback.put_nowait((generation, hz, audio))
        except Exception as exc:
            self.ui.write_log(f"SYS: Türkçe ses üretilemedi. {explain_error(exc)}")
            from actions.tts import speak_text
            if generation == self.epoch and not self._paused:
                speak_text(text)

    async def _local_conversation(self):
        while True:
            generation, text = await self.local_lines.get()
            if generation != self.epoch or self._paused:
                continue
            self.local_busy = True
            self.ui.set_state("THINKING")
            try:
                answer = await asyncio.to_thread(self.chat.ask, text)
                if generation != self.epoch or self._paused:
                    continue
                self.ui.write_log(f"Dex: {answer}")
                await self._speak_local(answer, generation)
            except Exception as exc:
                self.ui.write_log(f"ERR: Yerel sohbet. {explain_error(exc)}")
            finally:
                self.local_busy = False
                if generation == self.epoch and not self._paused:
                    self.ui.set_state("LISTENING")

    def _set_connection(self, session):
        self._recent_audio.clear()
        if getattr(self, "_typed_done", None):
            self._typed_done.set()
        self._stop_output()
        self.session = session
        self._last_user_text = ""
        self.out_queue = asyncio.Queue(maxsize=10) if session else self.local_audio
        while not self.local_audio.empty():
            self.local_audio.get_nowait()
        self.ui.set_online(session is not None)
        self.ui.set_state("PAUSED" if self._paused else "LISTENING")

    async def _cloud(self, key, model):
        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        try:
            options = tuple(dict.fromkeys((model, "gemini-2.5-flash-native-audio-preview-12-2025",
                                           "gemini-3.1-flash-live-preview")))
            for index, candidate in enumerate(options):
                try:
                    async with contextlib.AsyncExitStack() as stack:
                        async with asyncio.timeout(25):
                            session = await stack.enter_async_context(
                                client.aio.live.connect(model=candidate, config=self._build_config()))
                        while self.local_busy or self.playing or not self.playback.empty():
                            await asyncio.sleep(0.1)
                        if self.ui.local_only or self.reconfigure.is_set():
                            return
                        self._set_connection(session)
                        self.ui.write_debug(f"Gemini Live modeli: {candidate}")
                        try:
                            async with asyncio.TaskGroup() as tasks:
                                tasks.create_task(self._send_realtime())
                                tasks.create_task(self._receive_audio())
                        finally:
                            self._set_connection(None)
                    return
                except Exception as exc:
                    # Some servers accept setup and reject the model on the first turn.
                    if not model_unavailable(exc) or index == len(options) - 1:
                        raise
                    self.ui.write_log("SYS: Model bu hesapta kullanılamıyor. Diğer Live modeli deneniyor.")
        finally:
            await client.aio.aclose()
            client.close()

    async def _connections(self, model):
        delay = 2
        last_error = ""
        if self.ui.local_only or not get_app_config_value("gemini_api_key", ""):
            self.ui.set_online(False)
        while True:
            self.reconfigure.clear()
            self.gemini_blocked = False
            try:
                key = clean_gemini_key(get_app_config_value("gemini_api_key", ""))
            except ValueError as exc:
                self.ui.write_log("SYS: " + str(exc))
                key = ""
            if not key and not self.ui.local_only:
                self.ui.write_log("SYS: Gemini anahtarı okunamadı. Ayarlar bölümünden kendi anahtarını kaydet.")
            if self.ui.local_only or not key:
                await self.reconfigure.wait()
                continue
            start = time.monotonic()
            cloud = asyncio.create_task(self._cloud(key, model))
            change = asyncio.create_task(self.reconfigure.wait())
            try:
                await asyncio.wait((cloud, change), return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in (cloud, change):
                    task.cancel()
                error, _ = await asyncio.gather(cloud, change, return_exceptions=True)
            if self.reconfigure.is_set():
                delay = 2
                last_error = ""
                continue
            if time.monotonic() - start > 60:
                delay = 2
                last_error = ""
            reason = explain_error(error) if error else "Oturum kapandı."
            if error and free_tier_unavailable(error):
                # Access is a project decision. Do not retry or activate billing.
                self.gemini_blocked = True
                self.ui.write_debug("Gemini Live 1008 · Ücretsiz proje erişimi kapalı.")
                self.ui.write_log(f"SYS: {reason} Yerel sohbet açık.")
                await self.reconfigure.wait()
                delay = 2
                last_error = ""
                continue
            raw = str(cause(error)).lower() if error else ""
            if any(t in raw for t in ("api_key_invalid", "api key not valid", "401", "403", "permission_denied", "quota", "429")):
                delay = max(delay, 60)
            if reason != last_error:
                self.ui.write_debug(f"Live bağlantısı: {reason}")
                if "client inactivity" in raw:
                    self.ui.write_log("SYS: Boşta kalan oturum yenileniyor.")
                else:
                    self.ui.write_log(f"SYS: Yerel mod etkin. {reason} {delay} sn sonra yeniden denenecek.")
                last_error = reason
            try:
                await asyncio.wait_for(self.reconfigure.wait(), delay)
            except TimeoutError:
                delay = min(120, delay * 2)

    async def _reminders(self):
        from actions.agenda import due
        while True:
            if not self._paused:
                try:
                    for title in await asyncio.to_thread(due):
                        self.ui.write_log(f"Dex: Hatırlatma — {title}")
                        self.ui.play_notification_sound()
                except Exception as exc:
                    self.ui.write_log(f"ERR: Hatırlatıcılar. {explain_error(exc)}")
                    await asyncio.sleep(60)
            await asyncio.sleep(5)

    async def _start_runtime(self, audio, fmt, model):
        self._loop = asyncio.get_running_loop()
        self.ui.set_state("PAUSED" if self._paused else "LISTENING")
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(self._speaker(audio, fmt))
            tasks.create_task(self._microphone())
            tasks.create_task(self._reminders())
            tasks.create_task(self._prayer_notification_checker())
            tasks.create_task(self._recognize())
            tasks.create_task(self._local_conversation())
            tasks.create_task(self._connections(model))
