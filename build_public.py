"""Build only from explicitly selected source files."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
out = ROOT / "Yayin"
out.mkdir(exist_ok=True)
src = ROOT / "build/public-src"
src.mkdir(parents=True, exist_ok=True)
patterns = """app_config.py app_paths.py audio_input.py autostart.py
dex_startup.py main.py onboarding.py phone_desktop.py phone_panel.py setup_models.py ui.py
voice_runtime.py wakeup_listener.py updates.py update_ui.py release_notes.json actions/*.py core/prompt.txt core/VOSK-LICENSE.txt memory/*.py
mobile/android-direct/*.java mobile/android-direct/AndroidManifest.xml mobile/android-direct/build.py
mobile/assets/icon.png release_ci.py .github/workflows/dex-release.yml Dex.spec requirements.txt .gitignore build_public.py Setup.cs README.md tests/conftest.py tests/test_*.py""".split()
files = [p.relative_to(ROOT) for pattern in patterns for p in ROOT.glob(pattern)]
with zipfile.ZipFile(out / "Dex-Source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for p in files:
        (src/p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/p, src/p)
        archive.write(src/p, p.as_posix())
def package_download():
    with zipfile.ZipFile(out / "Dex-GitHub.zip", "w", zipfile.ZIP_STORED) as archive:
        for p in files:
            archive.write(ROOT / p, p.as_posix())
        archive.write(ROOT / "Dex-Setup.exe", "Dex-Setup.exe")
        for part in sorted((ROOT / "kurulum").glob("dex.[0-9][0-9][0-9]")):
            archive.write(part, part.relative_to(ROOT).as_posix())
    with (out / "SHA256SUMS.txt").open("w", encoding="ascii") as sums:
        for name in ("Dex-Setup.exe", "Dex.apk", "Dex-Source.zip", "Dex-GitHub.zip"):
            if (out / name).is_file():
                with (out / name).open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                sums.write(f"{digest}  {name}\n")


if "--source" in sys.argv:
    if (ROOT / "Dex-Setup.exe").exists():
        package_download()
    sys.exit()
def run(*args):
    subprocess.run(args, cwd=src, check=True)
if "--ci" in sys.argv:
    from updates import VERSION,version
    value = os.environ["DEX_VERSION"]
    if version(value) <= version(VERSION):
        raise ValueError("CI sürüm numarası geçersiz")
    module = src/"updates.py"
    data = module.read_text("utf8")
    needle = f'VERSION = "{VERSION}"'
    assert data.count(needle)==1
    module.write_text(data.replace(needle, f'VERSION = "{value}"'),encoding="utf8")
if "--package" not in sys.argv:
    import tempfile
    with tempfile.TemporaryDirectory(dir=ROOT/"build", prefix="pyinstaller-") as work:
        run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "--workpath", work, "Dex.spec")

app = src / "dist/Dex"
if "--ci" in sys.argv:
    # Carry forward the signed Android app without putting signing credentials on CI.
    previous=ROOT/"build/previous.zip"
    with previous.open("wb") as stream:
        for part in sorted((ROOT/"kurulum").glob("dex.[0-9][0-9][0-9]")):
            with part.open("rb") as chunk:
                shutil.copyfileobj(chunk,stream)
    with zipfile.ZipFile(previous) as archive:
        (ROOT/"mobile/Dex.apk").write_bytes(archive.read("Dex.apk"))
elif "--package" not in sys.argv and "--reuse-apk" not in sys.argv:
    subprocess.run([sys.executable, "mobile/android-direct/build.py"], cwd=ROOT, check=True)
shutil.copyfile(ROOT/"mobile/Dex.apk", app/"Dex.apk")
shutil.copyfile(app/"Dex.apk", out/"Dex.apk")
(app/"core").mkdir(exist_ok=True)
shutil.copyfile(src/"core/prompt.txt",app/"core/prompt.txt")
# Include the pinned recognizer in both standalone and split installers.
# Never pick up user-specific files from models/ or the local voice cache.
from setup_models import recognition_archive
speech = app / "_internal" / "speech"
speech.mkdir(parents=True, exist_ok=True)
with recognition_archive(ROOT/"build") as voice_files:
    voice_files.extractall(speech)
shutil.copyfile(src/"core/VOSK-LICENSE.txt", speech/"VOSK-LICENSE.txt")
payload = ROOT/"build/payload.zip"
with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
    for p in [app/"Dex.exe",app/"Dex.apk",app/"core/prompt.txt",*(app/"_internal").rglob("*")]:
        if p.is_file():
            z.write(p, p.relative_to(app).as_posix())
compiler = Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
def compile_setup(destination, resource, name):
    run(compiler, "/nologo", "/target:winexe", "/platform:x64", "/codepage:65001",
        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
        f"/resource:{resource},{name}", "/out:" + str(destination), "Setup.cs")


compile_setup(out / "Dex-Setup.exe", payload, "payload")
if "--ci" in sys.argv:
    sys.exit(0)
parts = ROOT / "kurulum"
parts.mkdir(exist_ok=True)
manifest = ROOT / "build/hashes.txt"
with payload.open("rb") as stream, manifest.open("w", encoding="ascii") as hashes:
    count = 0
    while block := stream.read(44 * 1024 * 1024):
        count += 1
        (parts / f"dex.{count:03d}").write_bytes(block)
        hashes.write(hashlib.sha256(block).hexdigest().upper() + "\n")
for part in parts.glob("dex.[0-9][0-9][0-9]"):
    if int(part.suffix[1:]) > count:
        part.unlink()
compile_setup(ROOT / "Dex-Setup.exe", manifest, "hashes")
package_download()
