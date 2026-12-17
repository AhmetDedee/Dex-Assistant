import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock

import audio_input
import main
import pytest
from ui import DexUI
from audio_input import (
    AudioInputDevice,
    DEFAULT_INPUT_DEVICE_ID,
    list_audio_input_devices,
    load_selected_audio_input,
    save_selected_audio_input,
)


def test_list_audio_input_devices_includes_supported_default_api_mics():
    devices = [
        {"hostApi": 0, "name": "Microsoft Sound Mapper - Input", "maxInputChannels": 2, "defaultSampleRate": 44100},
        {"hostApi": 0, "name": "USB microphone", "maxInputChannels": 1, "defaultSampleRate": 44100},
        {"hostApi": 1, "name": "Other API microphone", "maxInputChannels": 1, "defaultSampleRate": 48000},
        {"hostApi": 0, "name": "Output only", "maxInputChannels": 0, "defaultSampleRate": 44100},
    ]

    class Audio:
        def get_default_input_device_info(self):
            return {
                "hostApi": 0,
                "index": 1,
                "name": "Default microphone",
                "maxInputChannels": 1,
                "defaultSampleRate": 44100,
            }

        def get_host_api_info_by_index(self, index):
            assert index == 0
            return {"name": "MME"}

        def get_device_count(self):
            return len(devices)

        def get_device_info_by_index(self, index):
            return devices[index]

        def is_format_supported(self, rate, **kwargs):
            assert rate == 44100
            assert kwargs["input_channels"] == 1
            return True

    result = list_audio_input_devices(Audio(), 16000, 1, 8)

    assert result[0].identifier == DEFAULT_INPUT_DEVICE_ID
    assert [device.label for device in result] == [
        "Windows varsayılanı — Default microphone",
        "USB microphone",
    ]
    assert result[1].index == 1
    assert result[0].sample_rate == 44100
    assert result[1].sample_rate == 44100


def test_audio_input_selection_is_persisted_separately(monkeypatch, tmp_path):
    settings_path = tmp_path / "config" / "audio_input.json"
    monkeypatch.setattr(audio_input, "AUDIO_INPUT_SETTINGS_PATH", settings_path)

    save_selected_audio_input("MME::USB microphone")

    assert json.loads(settings_path.read_text(encoding="utf-8")) == {
        "device_id": "MME::USB microphone"
    }
    assert load_selected_audio_input() == "MME::USB microphone"


def test_selected_microphone_is_opened_explicitly(monkeypatch):
    audio = SimpleNamespace(open=Mock(return_value="stream"))
    monkeypatch.setattr(main, "pya", audio)
    live = object.__new__(main.DexLive)
    device = AudioInputDevice("MME::USB", "USB microphone", 4, 48000, 2)

    stream = asyncio.run(live._open_input_stream(device))

    assert stream == "stream"
    audio.open.assert_called_once_with(
        format=main.FORMAT,
        channels=2,
        rate=48000,
        input=True,
        frames_per_buffer=main._capture_frame_count(48000),
        input_device_index=4,
    )


def test_live_microphone_selection_reopens_input_stream(monkeypatch):
    audio_data = b"\x00\x00" * main._capture_frame_count(44100)
    live = object.__new__(main.DexLive)
    default_device = AudioInputDevice(
        DEFAULT_INPUT_DEVICE_ID, "Windows default", None, 44100, 1
    )
    live._default_input_device = default_device
    live._selected_input_device = default_device
    live._selected_input_device_id = DEFAULT_INPUT_DEVICE_ID
    live._input_devices = {
        DEFAULT_INPUT_DEVICE_ID: default_device,
        "MME::USB microphone": AudioInputDevice(
            "MME::USB microphone", "USB microphone", 4, 48000, 2
        )
    }
    live.out_queue = asyncio.Queue()
    live._paused = False
    live.wake_listener = SimpleNamespace(process_audio=Mock())
    live.ui = SimpleNamespace(muted=False, write_log=Mock())

    class FirstStream:
        def read(self, chunk_size, exception_on_overflow):
            assert chunk_size == main._capture_frame_count(44100)
            assert exception_on_overflow is False
            live.select_input_device("MME::USB microphone")
            return audio_data

        close = Mock()

    class SecondStream:
        def read(self, chunk_size, exception_on_overflow):
            assert chunk_size == main._capture_frame_count(48000)
            assert exception_on_overflow is False
            raise RuntimeError("stop test")

        close = Mock()

    audio = SimpleNamespace(open=Mock(side_effect=[FirstStream(), SecondStream()]))
    monkeypatch.setattr(main, "pya", audio)

    async def exercise_listener():
        task = asyncio.create_task(live._listen_audio())
        message = await asyncio.wait_for(live.out_queue.get(), timeout=1)
        with pytest.raises(RuntimeError, match="stop test"):
            await task
        return message

    message = asyncio.run(exercise_listener())

    assert len(message) == 2 * main.CHUNK_SIZE
    assert audio.open.call_count == 2
    assert audio.open.call_args_list[0].kwargs.get("input_device_index") is None
    assert audio.open.call_args_list[1].kwargs["input_device_index"] == 4
    assert audio.open.call_args_list[0].kwargs["rate"] == 44100
    assert audio.open.call_args_list[1].kwargs["rate"] == 48000
    live.wake_listener.process_audio.assert_called_once_with(audio_data)
    FirstStream.close.assert_called_once()
    SecondStream.close.assert_called_once()


def test_microphone_selector_updates_live_selection():
    class Menu:
        def __init__(self):
            self.items = []

        def delete(self, first, last):
            assert first == 0
            assert last == "end"
            self.items.clear()

        def add_command(self, **kwargs):
            self.items.append(kwargs)

    class MenuWidget:
        def __init__(self):
            self.menu = Menu()

        def __getitem__(self, key):
            assert key == "menu"
            return self.menu

    class Variable:
        def set(self, value):
            self.value = value

    ui = object.__new__(DexUI)
    ui._microphone_menu = MenuWidget()
    ui._microphone_var = Variable()
    ui.on_microphone_change = Mock()

    DexUI.set_microphone_options(
        ui,
        [
            ("system-default", "Windows default"),
            ("MME::USB microphone", "USB microphone"),
        ],
        "system-default",
    )
    DexUI._on_microphone_select(ui, "USB microphone")

    assert ui.selected_microphone_id == "MME::USB microphone"
    ui.on_microphone_change.assert_called_once_with("MME::USB microphone")


def test_native_stereo_pcm_is_downmixed_and_resampled():
    import struct

    source_samples = [1000, 3000] * 480
    source_data = struct.pack(f"<{len(source_samples)}h", *source_samples)

    converted = audio_input.convert_pcm16_to_live_rate(
        source_data,
        source_rate=48000,
        source_channels=2,
    )

    converted_samples = struct.unpack(
        f"<{len(converted) // 2}h", converted
    )
    assert len(converted_samples) == 160
    assert set(converted_samples) == {2000}


def test_microphone_gain_preserves_silence_and_avoids_clipping():
    import struct
    gain = audio_input.MicrophoneGain()
    for _ in range(30):
        amplified, peak = gain.process(struct.pack("<hh", 80, -100))
    assert peak == 100
    assert struct.unpack("<hh", amplified) == (640, -800)
    for sample in (0, 1, -1, -32768, 32767):
        data = struct.pack("<h", sample)
        assert gain.process(data) == (data, abs(sample))
