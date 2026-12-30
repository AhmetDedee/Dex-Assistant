"""Public Windows channel. All locations are fixed in the client."""
from pathlib import Path
import datetime
import json
import re
import os
import hashlib
import tempfile
import subprocess
import sys
from urllib.parse import urlparse

import requests

from app_config import CONFIG_DIR

VERSION = "1.1.0"
PROJECT = "https://github.com/AhmetDedee/Dex-Assistant"
LATEST = "https://api.github.com/repos/AhmetDedee/Dex-Assistant/releases/latest"
ASSET = "Dex-Setup.exe"
MARKER = "\n\n### Kod değişiklikleri\n\n"
PREFERENCE = CONFIG_DIR / "declined-update.txt"


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", value):
        raise ValueError("Geçersiz sürüm.")
    return tuple(map(int,value.split(".")))


def validate(info):
    version(info["version"])
    datetime.date.fromisoformat(info["date"])
    for key in ("notes","code"):
        value = info[key]
        if not isinstance(value,str) or not value.strip() or len(value)>50000 or "\x00" in value:
            raise ValueError("Geçersiz sürüm açıklaması.")
    return info


def decline(value):
    version(value)
    PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
    PREFERENCE.write_text(value,encoding="ascii")


def eligible(info, manual=False):
    if version(info["version"]) <= version(VERSION):
        return False
    if not manual:
        try:
            if PREFERENCE.read_text(encoding="ascii").strip()==info["version"]:
                return False
        except (OSError,UnicodeError):
            pass
    return True


def read_metadata():
    with requests.get(LATEST,stream=True,timeout=(4,10),allow_redirects=False,
                      headers={"Accept":"application/vnd.github+json"}) as response:
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ValueError("Duyuru alınamadı.")
        data = bytearray()
        for chunk in response.iter_content(16384):
            data.extend(chunk)
            if len(data)>512*1024:
                raise ValueError("Duyuru çok büyük.")
    return json.loads(data.decode("utf8"))


def asset_url(value):
    version(value)
    return f"{PROJECT}/releases/download/dex-{value}/{ASSET}"


def check(manual=False):
    release = read_metadata()
    if not release or release.get("draft") or release.get("prerelease"):
        return None
    tag = release["tag_name"]
    if not tag.startswith("dex-"):
        return None
    value = tag[4:]
    if not eligible({"version":value},manual):
        return None
    assets = [a for a in release["assets"] if a["name"] == ASSET and a["state"]=="uploaded"]
    if len(assets)!=1 or assets[0]["browser_download_url"] != asset_url(value):
        raise ValueError("Kurulum kaynağı doğrulanamadı.")
    asset = assets[0]
    digest = asset.get("digest") or ""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}",digest) or not 0 < asset["size"] <= 512*1024*1024:
        raise ValueError("Paket özeti doğrulanamadı.")
    notes, _, code = (release.get("body") or "").replace("\r\n","\n").partition(MARKER)
    return validate(dict(version=value,date=release["published_at"][:10],
                         notes=notes,code=code or "Kaynak kodu GitHub üzerinden inceleyebilirsin.",
                         size=asset["size"],sha256=digest[7:]))


def download(info, progress, folder):
    url = asset_url(info["version"])
    total = info["size"]
    output = folder / ASSET
    digest = hashlib.sha256()
    # Allow only the GitHub release endpoint and its HTTPS asset hosts.
    for _ in range(4):
        with requests.get(url,stream=True,timeout=(8,40),allow_redirects=False) as response:
            if response.is_redirect:
                url = response.headers["Location"]
                dest = urlparse(url)
                if dest.scheme!="https" or dest.hostname not in {
                    "release-assets.githubusercontent.com","objects.githubusercontent.com",
                    "github-releases.githubusercontent.com"} or dest.port not in (443,None):
                    raise ValueError("Güvenilmeyen indirme adresi.")
                continue
            if response.status_code != 200:
                raise OSError("Paket indirilemedi.")
            with output.open("xb") as stream:
                for chunk in response.iter_content(256*1024):
                    if stream.tell()+len(chunk)>total:
                        raise ValueError("Beklenmeyen dosya boyutu.")
                    digest.update(chunk)
                    stream.write(chunk)
                    progress(int(stream.tell()*100/total))
            if output.stat().st_size!=total or digest.hexdigest()!=info["sha256"]:
                raise ValueError("İndirilen paket doğrulanamadı.")
            return output
    raise ValueError("Çok fazla yönlendirme.")


def installed():
    return bool(getattr(sys,"frozen",False) and
                Path(sys.executable).resolve()==(Path(os.environ["LOCALAPPDATA"])/"Programs/Dex/Dex.exe").resolve())


def install(info, progress):
    if not installed():
        raise ValueError("Güncelleme için kurulu Dex gerekli.")
    staged=Path(os.environ["LOCALAPPDATA"])/"DexUpdater"
    staged.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dex-update-",dir=staged) as temp:
        package=download(info,progress,Path(temp))
        # Keep one verified installer outside the running Dex directory.
        dest=staged/ASSET
        package.replace(dest)
        subprocess.Popen([str(dest),"--update",str(os.getpid())],cwd=staged,close_fds=True)
