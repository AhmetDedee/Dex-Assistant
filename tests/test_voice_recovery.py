"""Reproduce the first-command failures without credentials or actual devices."""
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock, call
import pytest
import main
import voice_runtime
import audio_input
from actions import local_assistant, inline_writer

DENIED = ("1008 None. The Gemini API free tier is not available for this project. "
          "To use the Gemini API, please set up billing to upgrade to the paid tier.")


def test_free_tier_rejection_waits_for_user_and_uses_local_chat(monkeypatch):
    async def run():
        ui=Mock(muted=False,paused=False,local_only=False)
        live=main.DexLive(ui)
        calls=[]
        retried=asyncio.Event()
        async def cloud(key,model):
            calls.append(model)
            if len(calls)==1:
                live._set_connection(Mock())
                live._set_connection(None)
                raise ExceptionGroup("receive",[RuntimeError(DENIED)])
            retried.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(voice_runtime,"get_app_config_value",lambda *_:"synthetic-test-key")
        monkeypatch.setattr(live,"_cloud",cloud)
        monkeypatch.setattr(main,"generate_inline_code",Mock(side_effect=AssertionError))
        live.chat.ask=Mock(return_value="print(3)")
        task=asyncio.create_task(live._connections("test-model"))
        try:
            async with asyncio.timeout(2):
                while not live.gemini_blocked:
                    await asyncio.sleep(.01)
            assert calls==["test-model"] and live.session is None
            assert live._on_inline_write("üç yaz")=="print(3)"
            live.chat.ask.assert_called_once_with("üç yaz",code=True)
            assert any("ücretsiz" in c.args[0] for c in ui.write_log.call_args_list)
            assert all("1008" not in c.args[0] for c in ui.write_log.call_args_list)
            live.reconfigure.set()
            await asyncio.wait_for(retried.wait(),2)
            assert not live.gemini_blocked and len(calls)==2
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    asyncio.run(run())


def test_free_tier_is_not_a_missing_model():
    error=RuntimeError(DENIED)
    assert not voice_runtime.model_unavailable(error)
    assert "ücretsiz" in voice_runtime.explain_error(error)


def test_local_greeting():
    assert local_assistant.local_action("Dex")=="Buradayım, seni dinliyorum."


def test_microphone_host_error_uses_same_device_in_native_format():
    audio=Mock()
    audio.get_device_count.return_value=0
    audio.get_device_info_by_index.return_value={"name":"USB audio","index":4,"maxInputChannels":2,
                                                  "defaultSampleRate":48000}
    audio.open.side_effect=[OSError(-9999,"Unanticipated host error"),"opened"]
    device=audio_input.AudioInputDevice("USB","USB audio",4,16000,1)
    assert audio_input.open_capture(audio,device,8,lambda hz:hz//25)==("opened",48000,2)
    assert audio.open.call_args.kwargs["input_device_index"]==4
    assert audio.open.call_args.kwargs["frames_per_buffer"]==1920


def test_mic_host_error_never_opens_unrelated_input():
    audio=Mock()
    audio.get_device_count.return_value=2
    info={"name":"USB","index":0,"hostApi":0,"defaultSampleRate":44100,"maxInputChannels":1}
    other=dict(info,name="Camera",index=1,hostApi=2)
    audio.get_device_info_by_index.side_effect=lambda i:[info,other][i]
    audio.open.side_effect=OSError(-9999,"Unanticipated host error")
    with pytest.raises(OSError):
        audio_input.open_capture(audio,audio_input.AudioInputDevice("USB","USB",0),8,lambda hz:640)
    assert all(c.kwargs["input_device_index"]==0 for c in audio.open.call_args_list)


def test_speaker_uses_same_named_endpoint_on_different_host():
    audio=Mock()
    audio.get_device_count.return_value=2
    info=dict(name="Headset",index=0,hostApi=0,defaultSampleRate=44100,maxOutputChannels=2)
    audio.get_default_output_device_info.return_value=info
    audio.get_device_info_by_index.side_effect=[info,dict(info,index=1,hostApi=1)]
    error=OSError(-9999,"Unanticipated host error")
    audio.open.side_effect=[error,error,"stream"]
    assert voice_runtime.open_output(audio,8,24000)==("stream",44100,2)
    assert audio.open.call_args.kwargs["output_device_index"]==1


def test_bundled_model_precedes_old_incomplete_copy(tmp_path,monkeypatch):
    import vosk
    local_assistant.speech_model.cache_clear()
    bundled=tmp_path/"speech"
    bundled.mkdir()
    (bundled/"final.mdl").touch()
    monkeypatch.setattr(local_assistant,"BUNDLED_ASR",bundled)
    monkeypatch.setattr(local_assistant,"MODELS",tmp_path/"bad")
    monkeypatch.setattr(vosk,"Model",Mock(return_value="ok"))
    try:
        assert local_assistant.speech_model()=="ok"
        vosk.Model.assert_called_once_with(local_assistant.model_path(bundled))
    finally:
        local_assistant.speech_model.cache_clear()


def test_slow_clipboard_copy_retries_same_selection(monkeypatch):
    board=Mock()
    board.paste.side_effect=["old","","\"hello\"","\"hello\""]
    hotkey=Mock()
    monkeypatch.setattr(inline_writer,"pyperclip",board)
    monkeypatch.setattr(inline_writer,"check_target",Mock())
    monkeypatch.setattr(inline_writer,"navigate",Mock())
    monkeypatch.setattr(inline_writer,"time",SimpleNamespace(sleep=Mock(),monotonic=Mock(side_effect=[0,.01,1.1,2,2.1])))
    monkeypatch.setattr(inline_writer.pyautogui,"hotkey",hotkey)
    assert inline_writer.read_line(123)=='"hello"'
    assert hotkey.call_args_list==[call("ctrl","c",_pause=False)]*2
    board.copy.assert_called_with("old")
