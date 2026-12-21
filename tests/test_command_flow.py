import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
import main
from actions.screen_commands import get_screen_command_action


def test_two_typed_turns_stay_separate():
    async def scenario():
        live = object.__new__(main.DexLive)
        live._paused = False
        live.ui = SimpleNamespace(local_only=False)
        live.session = SimpleNamespace(send_realtime_input=AsyncMock())
        first = asyncio.create_task(live._send_text(live.session,"bir"))
        second = asyncio.create_task(live._send_text(live.session,"iki"))
        await asyncio.sleep(0)
        assert live._last_user_text == "bir"
        assert live.session.send_realtime_input.await_count == 1
        live._typed_done.set()
        await asyncio.wait_for(first,1)
        await asyncio.sleep(0)
        assert live._last_user_text == "iki"
        live._typed_done.set()
        await asyncio.wait_for(second,1)
        assert live.session.send_realtime_input.await_count == 2
    asyncio.run(scenario())


def test_screen_phrases_and_guards():
    assert get_screen_command_action("Dex, ekrandaki soruyu çöz!") == "solve"
    assert get_screen_command_action("Ekrandaki soruyu çöz") == "solve"
    assert not get_screen_command_action("Ekrandaki soruyu çözme")
    live = object.__new__(main.DexLive)
    live.ui = SimpleNamespace(local_only=True)
    call = SimpleNamespace(name="solve_screen_question", id="1", args={})
    assert "yalnızca" in asyncio.run(live._execute_tool(call)).response["result"]


def test_audio_offline_does_not_crash(monkeypatch):
    def unavailable():
        raise OSError("no device")
    monkeypatch.setattr(main,"pya",None)
    monkeypatch.setattr(main.pyaudio,"PyAudio",unavailable)
    assert main.get_pyaudio() is None
