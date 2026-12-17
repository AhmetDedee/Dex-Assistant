"""Download missing Turkish voice files on installation, never during local use."""
from io import BytesIO
import tempfile
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

import requests

from actions.local_assistant import ASR, VOICE, MODELS, CHAT


def fetch(url):
    result = requests.get(url, timeout=(10, 180))
    result.raise_for_status()
    return result.content


def install():
    MODELS.mkdir(exist_ok=True)
    if not all((MODELS / ASR / f).is_file() for f in ("final.mdl", "Gr.fst", "HCLr.fst", "ivector/final.ie")):
        archive = fetch(f"https://alphacephei.com/vosk/models/{ASR}.zip")
        with ZipFile(BytesIO(archive)) as bundle:
            if any(not (MODELS / item).resolve().is_relative_to(MODELS / ASR)
                   for item in bundle.namelist()):
                raise ValueError("Unexpected model path")
            with tempfile.TemporaryDirectory(dir=MODELS) as work:
                bundle.extractall(work)
                shutil.copytree(Path(work) / ASR, MODELS / ASR, dirs_exist_ok=True)
    for name in (VOICE, VOICE + ".json"):
        target = MODELS / name
        if not target.exists():
            data = fetch("https://huggingface.co/rhasspy/piper-voices/resolve/main/tr/tr_TR/dfki/medium/" + name)
            temp = target.with_suffix(".part")
            temp.write_bytes(data)
            temp.replace(target)
if __name__ == "__main__":
    install()
