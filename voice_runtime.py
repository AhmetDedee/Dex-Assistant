"""One microphone, mutually exclusive local and cloud consumers."""
import asyncio
import contextlib
import re
import time

from google import genai

from actions.local_assistant import LocalChat, recognizer, synthesize, transcribe
from app_config import get_app_config_value


def explain_error(exc):
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    message = re.sub(r"AIza[\w-]+|(?i:key=)[^&\s]+", "***", str(exc))
    if "429" in message or "quota" in message.lower():
        return "Gemini kota sınırına ulaşıldı."
    if "API_KEY_INVALID" in message or "403" in message:
        return "Gemini API anahtarını ve erişim izinlerini kontrol edin."
    return f"{type(exc).__name__}: {message[:180]}"


class VoiceRuntime:
    def _init_runtime(self):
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
                        stream = await asyncio.to_thread(
                            audio.open, format=fmt, channels=1, rate=hz, output=True
                        )
                        rate = hz
                    self.ui.set_state("SPEAKING")
                    for i in range(0, len(data), 4096):
                        if generation != self.epoch or self._paused:
                            break
                        block = data[i:i+4096]
                        await asyncio.to_thread(stream.write, block)
                        self.played_bytes += len(block)
                except Exception as exc:
                    self.ui.write_log(f"ERR: Hoparlör kullanılamıyor. {explain_error(exc)}")
                    self._stop_output()
                    if stream:
                        with contextlib.suppress(Exception):
                            stream.close()
                        stream = None
                finally:
                    if self.playback.empty():
                        await asyncio.sleep(0.12)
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
                await asyncio.sleep(15)

    def _queue_local(self, text):
        if self.local_lines.full():
            self.ui.write_log("SYS: Önceki yerel isteklerin bitmesini bekleyin.")
        else:
            self.local_lines.put_nowait((self.epoch, text))

    async def _recognize(self):
        engine = None
        generation = -1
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
                if text and generation == self.epoch and not self._paused and not self.ui.muted:
                    self.ui.mark_user_activity(True)
                    self.ui.write_log(f"Siz: {text}")
                    if not self._handle_visibility_command(text):
                        self._queue_local(text)
            except Exception as exc:
                self.ui.write_log(f"ERR: Yerel ses tanıma kullanılamıyor. {explain_error(exc)}")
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
            async with contextlib.AsyncExitStack() as stack:
                async with asyncio.timeout(15):
                    session = await stack.enter_async_context(
                        client.aio.live.connect(model=model, config=self._build_config())
                    )
                while self.local_busy or self.playing or not self.playback.empty():
                    await asyncio.sleep(0.1)
                if self.ui.local_only or self.reconfigure.is_set():
                    return
                self._set_connection(session)
                try:
                    async with asyncio.TaskGroup() as tasks:
                        tasks.create_task(self._send_realtime())
                        tasks.create_task(self._receive_audio())
                finally:
                    self._set_connection(None)
        finally:
            await client.aio.aclose()
            client.close()

    async def _connections(self, model):
        delay = 15
        last_error = ""
        if self.ui.local_only or not get_app_config_value("gemini_api_key", ""):
            self.ui.set_online(False)
        while True:
            self.reconfigure.clear()
            key = str(get_app_config_value("gemini_api_key", "") or "").strip()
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
                delay = 15
                continue
            if time.monotonic() - start > 60:
                delay = 15
                last_error = ""
            reason = explain_error(error) if error else "Oturum kapandı."
            if reason != last_error:
                self.ui.write_log(f"SYS: Gemini kullanılamıyor. Yerel mod etkin. {reason}")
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
