"""Download missing Turkish voice files on installation, never during local use."""
from io import BytesIO
import hashlib
import tempfile
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

import requests

from actions.local_assistant import ASR, VOICE, MODELS, BUNDLED_ASR, speech_model, voice


def fetch(url):
    result = requests.get(url, timeout=(10, 180))
    result.raise_for_status()
    return result.content


def recognition_archive(cache):
    archive = cache / (ASR + ".zip")
    expected = "8c8d07cec1bce31add14967c16891c84152cdf76d391e33c08278119b9ea96e5"
    data = archive.read_bytes() if archive.exists() else b""
    if hashlib.sha256(data).hexdigest() != expected:
        data = fetch(f"https://alphacephei.com/vosk/models/{ASR}.zip")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Türkçe ses modeli doğrulanamadı.")
        archive.write_bytes(data)
    return ZipFile(BytesIO(data))


def install():
    MODELS.mkdir(exist_ok=True)
    if not BUNDLED_ASR.is_dir() and not (MODELS / ASR / "final.mdl").exists():
        with tempfile.TemporaryDirectory(dir=MODELS) as work:
            with recognition_archive(Path(work)) as bundle:
                bundle.extractall(work)
            shutil.copytree(Path(work) / ASR, MODELS / ASR, dirs_exist_ok=True)
    speech_model()
    try:
        voice()
        return
    except Exception:
        pass
    for name in (VOICE, VOICE + ".json"):
        target = MODELS / name
        data = fetch("https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/" + name)
        temp = target.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(target)
    voice()
if __name__ == "__main__":
    install()
