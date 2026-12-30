import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
import pytest
import main
import voice_runtime
import app_config
from ui import DexUI


def instance():
    ui = Mock(local_only=False, paused=False, muted=False)
    return main.DexLive(ui)


@pytest.mark.parametrize("text",["Dex kapan","Deks, kapan!","DEX'İ KAPAT","Dex kendini kapat","kapan","De x kapan","kapa","Dex kapan lütfen"])
def test_exit(text):
    live = instance()
    live._on_text_command(text)
    live.ui.root.after.assert_called_once_with(0,live.ui._shutdown)


@pytest.mark.parametrize("text",["Bilgisayarı kapat","Dex kapanma","Dex kapanınca ne oluyor?",
                                 "şu pencereyi kapat","Opera'yı kapat","ekrandaki cevabı göster","Dex kapatmadan önce kaydet"])
def test_not_exit(text):
    live = instance()
    assert not live._handle_local_command(text)
    live.ui.root.after.assert_not_called()


def test_offline_speech(monkeypatch):
    async def run():
        live = instance()
        monkeypatch.setattr(voice_runtime,"recognizer",lambda: object())
        monkeypatch.setattr(voice_runtime,"transcribe",lambda *_:"deks kapan")
        live.local_audio.put_nowait(b"pcm")
        task=asyncio.create_task(live._recognize())
        try:
            for _ in range(100):
                if live.ui.root.after.called: break
                await asyncio.sleep(.01)
            live.ui.root.after.assert_called_once_with(0,live.ui._shutdown)
            assert live.local_lines.empty()
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_cloud_speech_only_after_final():
    async def run():
        live = instance()
        async def receive():
            for part in ["Dex, ","kapan."]:
                live.ui.root.after.assert_not_called()
                yield SimpleNamespace(tool_call=None,server_content=SimpleNamespace(
                    input_transcription=SimpleNamespace(text=part),output_transcription=None,
                    model_turn=None,turn_complete=part=="kapan."))
            await asyncio.Event().wait()
        live.session=SimpleNamespace(receive=receive)
        task=asyncio.create_task(live._receive_audio())
        await asyncio.sleep(.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
        live.ui.root.after.assert_called_once_with(0,live.ui._shutdown)
    asyncio.run(run())


def test_local_then_save_key(monkeypatch,tmp_path):
    monkeypatch.setattr(app_config,"CONFIG_DIR",tmp_path)
    monkeypatch.setattr(app_config,"CONFIG_PATH",tmp_path/"api_keys.json")
    app_config.save_app_config({"local_only":True,"setup_done":True})
    ui=Mock(local_only=True,_current_voice="Charon")
    ui.youtube_api_entry.get.return_value=""
    ui.youtube_handle_entry.get.return_value=""
    for key in ("test-000000000000001","test-000000000000002",""):
        ui.api_entry.get.return_value="  "+key+"  "
        DexUI._save_api_key(ui)
        assert app_config.get_app_config_value("gemini_api_key")==key
        assert ui.local_only==app_config.get_app_config_value("local_only")== (not bool(key))
        if key:assert key not in app_config.CONFIG_PATH.read_text()
    assert ui.on_mode_change.call_count==3


@pytest.mark.parametrize("error,reason",[("403 permission denied","erişimi"),("429","kota"),
 ("API_KEY_INVALID","kabul"),("getaddrinfo failed","DNS"),("SSL: certificate failed","sertifika"),
 ("model not found 404","modeli"),("503","geçici")])
def test_error_classification(error,reason):
    group=ExceptionGroup("connection",[RuntimeError(error+" ?key=secret")])
    msg=voice_runtime.explain_error(group)
    assert reason in msg and "secret" not in msg

@pytest.mark.parametrize("caption,expected", [
    ("Dex kapan.", True), ("Deks kap an", True), ("Dex i kapat", True),
    ("Tek kapan.", True), ("Des cabanes", True),
    ("Dex kapanma", False), ("Dex bilgisayarı kapat", False),
    ("Dex Opera kapat", False), ("Dex kapan ne demek", False)])
def test_exit_tool_before_caption(caption, expected):
    async def run():
        live = instance()
        live._last_user_text = "önceki komut"
        done = asyncio.Event()
        async def receive():
            call = SimpleNamespace(name="shutdown_dex", id="exit", args={"spoken_command":"Dex kapan"})
            yield SimpleNamespace(tool_call=SimpleNamespace(function_calls=[call]),server_content=None)
            live.ui.root.after.assert_not_called()
            reply = live.session.send_tool_response.await_args.kwargs["function_responses"][0]
            assert "açık kaldı" not in reply.response["result"]
            yield SimpleNamespace(tool_call=None,server_content=SimpleNamespace(
                turn_complete=True,model_turn=None,output_transcription=None,
                input_transcription=SimpleNamespace(text=caption)))
            done.set()
            await asyncio.Event().wait()
        live.session = SimpleNamespace(receive=receive,send_tool_response=AsyncMock())
        task = asyncio.create_task(live._receive_audio())
        try:
            await asyncio.wait_for(done.wait(), 2)
            assert live.ui.root.after.call_count == int(expected)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize("text,confirmed,expected", [
    ("Det skal komme",True,True), ("Det skal komme",False,False),
    ("Dex kapanma", True, False), ("Opera kapat",True,False),
    ("Dex bilgisayarı kapat",True,False)])
def test_voice_recheck(monkeypatch,text,confirmed,expected):
    live=instance()
    live._recent_audio.extend(b"pcm")
    check=Mock(return_value=confirmed)
    monkeypatch.setattr(main,"confirm_voice_shutdown",check)
    result=asyncio.run(live._verify_exit(text,""))
    assert main.is_dex_shutdown(result) == expected


def test_output_rate_fallback():
    dev = Mock()
    dev.open.side_effect = [OSError("unsupported"),"stream"]
    dev.get_default_output_device_info.return_value={"defaultSampleRate":48000,"maxOutputChannels":2}
    stream,hz,channels=voice_runtime.open_output(dev,main.FORMAT,24000)
    assert (stream,hz,channels)==("stream",48000,2)
    assert len(voice_runtime.output_pcm(bytes(480),24000,hz,channels))==1920


def test_bad_first_tool_does_not_break_next_voice_response():
    async def run():
        live=instance()
        next_turn=asyncio.Event()
        live._execute_tool=AsyncMock(side_effect=RuntimeError("failure"))
        async def receive():
            call=SimpleNamespace(name="sys_info",args={},id="one")
            yield SimpleNamespace(tool_call=SimpleNamespace(function_calls=[call]),server_content=None)
            yield SimpleNamespace(server_content=SimpleNamespace(turn_complete=True))
            part=SimpleNamespace(inline_data=SimpleNamespace(data=b"pcm",mime_type="audio/pcm"))
            yield SimpleNamespace(server_content=SimpleNamespace(
                turn_complete=True,model_turn=SimpleNamespace(parts=[part])))
            next_turn.set()
            await asyncio.Event().wait()
        live.session=SimpleNamespace(receive=receive,send_tool_response=AsyncMock())
        task=asyncio.create_task(live._receive_audio())
        try:
            await asyncio.wait_for(next_turn.wait(),2)
            live.session.send_tool_response.assert_awaited_once()
            assert live.playback.get_nowait()[2]==b"pcm"
            assert not task.done()
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


@pytest.mark.parametrize("caption", ["", "<noise>", "Merhaba"])
def test_empty_answer_leaves_ui_listening(caption):
    async def run():
        live=instance()
        done=asyncio.Event()
        async def receive():
            yield SimpleNamespace(server_content=SimpleNamespace(turn_complete=True,
                input_transcription=SimpleNamespace(text=caption)))
            done.set()
            await asyncio.Event().wait()
        live.session=SimpleNamespace(receive=receive)
        task=asyncio.create_task(live._receive_audio())
        try:
            await asyncio.wait_for(done.wait(),2)
            assert not any(call.args[0]=="ERROR" for call in live.ui.set_state.call_args_list)
            assert live.ui.set_state.call_args.args==("LISTENING",)
            assert not task.done()
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_model_denied_on_first_input_switches_without_replaying(monkeypatch):
    import contextlib
    async def run():
        live=instance()
        live._build_config=Mock(return_value={})
        client=Mock()
        client.aio.aclose=AsyncMock()
        monkeypatch.setattr(voice_runtime.genai,"Client",Mock(return_value=client))
        sent=[]
        second=asyncio.Event()
        async def receive():
            if len(sent)==1:
                raise RuntimeError("model not found")
            second.set()
            await asyncio.Event().wait()
            yield
        @contextlib.asynccontextmanager
        async def connect(model,config):
            sent.append(model)
            yield SimpleNamespace(receive=receive,send_realtime_input=AsyncMock())
        client.aio.live.connect=connect
        task=asyncio.create_task(live._cloud("fake","unsupported"))
        try:
            await asyncio.wait_for(second.wait(),3)
            assert len(sent)==2 and sent[0]!=sent[1]
            assert live.session and not task.done()
            live.session.send_realtime_input.assert_not_awaited()
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_temporary_disconnect_reconnects_and_does_not_repeat_commands(monkeypatch):
    async def run():
        live=instance()
        monkeypatch.setattr(voice_runtime,"get_app_config_value",lambda *_:"synthetic-test-key")
        connected=asyncio.Event()
        attempts=[]
        async def cloud(key,model):
            attempts.append(model)
            if len(attempts)==1:
                raise ConnectionError("1006")
            connected.set()
            await asyncio.Event().wait()
        live._cloud=cloud
        task=asyncio.create_task(live._connections("test"))
        try:
            await asyncio.wait_for(connected.wait(),4)
            assert attempts==["test","test"]
            assert live.local_lines.empty()
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())
