from __future__ import annotations

import json
import struct
from dataclasses import dataclass

from app_paths import APP_DIR


DEFAULT_INPUT_DEVICE_ID = "system-default"
AUDIO_INPUT_SETTINGS_PATH = APP_DIR / "config" / "audio_input.json"


@dataclass(frozen=True)
class AudioInputDevice:
    identifier: str
    label: str
    index: int | None
    sample_rate: int = 16000
    channels: int = 1


def _supported_capture_format(audio, index, info, fallback_rate, preferred_channels, audio_format):
    sample_rate = int(round(float(info.get("defaultSampleRate") or fallback_rate)))
    max_channels = max(1, int(info.get("maxInputChannels", preferred_channels)))
    for channel_count in dict.fromkeys((preferred_channels, 1, 2, max_channels)):
        if channel_count > max_channels:
            continue
        try:
            audio.is_format_supported(
                sample_rate,
                input_device=index,
                input_channels=channel_count,
                input_format=audio_format,
            )
        except (ValueError, OSError):
            continue
        return sample_rate, channel_count
    return None


def list_audio_input_devices(
    audio,
    sample_rate: int,
    channels: int,
    audio_format: int,
) -> list[AudioInputDevice]:
    default_info = audio.get_default_input_device_info()
    default_api_index = int(default_info["hostApi"])
    default_api = audio.get_host_api_info_by_index(default_api_index)
    default_index = int(default_info["index"])
    default_name = str(default_info.get("name", ""))
    default_format = _supported_capture_format(
        audio, default_index, default_info, sample_rate, channels, audio_format
    )
    default_rate, default_channels = default_format or (sample_rate, channels)
    devices = [
        AudioInputDevice(
            DEFAULT_INPUT_DEVICE_ID,
            f"Windows varsayılanı — {default_name}",
            None,
            default_rate,
            default_channels,
        )
    ]

    for index in range(audio.get_device_count()):
        info = audio.get_device_info_by_index(index)
        if (
            int(info.get("hostApi", -1)) != default_api_index
            or int(info.get("maxInputChannels", 0)) <= 0
        ):
            continue

        name = str(info.get("name", "")).strip()
        if "Ã" in name or "Å" in name:
            try:
                name = name.encode("cp1252").decode("utf-8")
            except UnicodeError:
                pass
        if (
            not name
            or "sound mapper" in name.lower()
            or "ses eşleştiricisi" in name.lower()
        ):
            continue
        capture_format = _supported_capture_format(
            audio, index, info, sample_rate, channels, audio_format
        )
        if capture_format is None:
            continue

        api_name = str(default_api.get("name", ""))
        identifier = f"{api_name}::{name}"
        if any(device.identifier == identifier for device in devices):
            identifier = f"{identifier}::{index}"
        label = name
        if any(device.label == label for device in devices):
            label = f"{name} ({index})"
        capture_rate, capture_channels = capture_format
        devices.append(
            AudioInputDevice(
                identifier, label, index, capture_rate, capture_channels
            )
        )

    return devices


def convert_pcm16_to_live_rate(
    data: bytes,
    source_rate: int,
    source_channels: int,
    target_rate: int = 16000,
) -> bytes:
    if source_rate <= 0 or target_rate <= 0 or source_channels <= 0:
        raise ValueError("Ses örnekleme hızı ve kanal sayısı pozitif olmalı.")
    if len(data) % (2 * source_channels):
        raise ValueError("PCM ses verisi kanal/örnek sınırında değil.")

    sample_count = len(data) // 2
    if sample_count == 0:
        return b""
    samples = struct.unpack(f"<{sample_count}h", data)
    if source_channels == 1:
        mono = samples
    else:
        mono = tuple(
            sum(samples[index:index + source_channels]) // source_channels
            for index in range(0, sample_count, source_channels)
        )

    if source_rate == target_rate:
        return struct.pack(f"<{len(mono)}h", *mono)

    source_count = len(mono)
    target_count = max(1, round(source_count * target_rate / source_rate))
    converted = []
    for index in range(target_count):
        source_position = index * source_rate / target_rate
        left = min(int(source_position), source_count - 1)
        right = min(left + 1, source_count - 1)
        fraction = source_position - left
        value = round(mono[left] + (mono[right] - mono[left]) * fraction)
        converted.append(max(-32768, min(32767, value)))

    return struct.pack(f"<{len(converted)}h", *converted)


def load_selected_audio_input() -> str | None:
    try:
        raw = json.loads(AUDIO_INPUT_SETTINGS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None

    if not isinstance(raw, dict):
        raise ValueError("Ses ayar dosyasının biçimi geçersiz.")
    identifier = raw.get("device_id")
    if identifier is not None and not isinstance(identifier, str):
        raise ValueError("Ses ayarındaki mikrofon kimliği metin olmalı.")
    return identifier


def save_selected_audio_input(identifier: str) -> None:
    AUDIO_INPUT_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    AUDIO_INPUT_SETTINGS_PATH.write_text(
        json.dumps({"device_id": identifier}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

class MicrophoneGain:
    """Bounded mono PCM gain. Leave digital silence and full-scale audio alone."""
    def __init__(self):
        self.gain = 1.0

    def process(self, pcm):
        samples = memoryview(pcm).cast("h")
        peak = max(max(samples, default=0), -min(samples, default=0))
        if peak < 12:
            return pcm, peak
        target = min(8.0, max(1.0, 6000 / peak))
        self.gain = min(target, self.gain + 0.35)
        if self.gain == 1:
            return pcm, peak
        return struct.pack(f"<{len(samples)}h", *(int(x*self.gain) for x in samples)), peak


def matching_endpoints(audio, selected, capability):
    """Prefer another Windows host API for the same named device only."""
    name = str(selected.get("name", "")).casefold().strip()
    if not name:
        return
    for i in range(audio.get_device_count()):
        try:
            info = audio.get_device_info_by_index(i)
        except (OSError, ValueError):
            continue
        if (info.get("hostApi") != selected.get("hostApi")
                and info.get(capability, 0) and str(info.get("name","")).casefold().strip() == name):
            yield i, info


def open_capture(audio, device, fmt, frames_for_rate, *, prefer_native=False):
    def start(index, rate, channels):
        params = dict(format=fmt, channels=channels, rate=rate, input=True,
                      frames_per_buffer=frames_for_rate(rate))
        if index is not None:
            params["input_device_index"] = index
        return audio.open(**params), rate, channels

    if not prefer_native:
        try:
            return start(device.index, device.sample_rate, device.channels)
        except (OSError, ValueError):
            pass
    info = (audio.get_default_input_device_info() if device.index is None else
            audio.get_device_info_by_index(device.index))
    last_error = None
    for index, endpoint in [(int(info["index"]), info), *matching_endpoints(audio, info, "maxInputChannels")]:
        rate = round(endpoint["defaultSampleRate"])
        channels = min(2, int(endpoint["maxInputChannels"]))
        for count in dict.fromkeys((channels, 1)):
            try:
                return start(index, rate, count)
            except (OSError, ValueError) as exc:
                last_error = exc
    raise last_error
