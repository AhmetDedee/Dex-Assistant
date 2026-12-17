"""Build only from explicitly selected source files."""
from pathlib import Path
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
voice_runtime.py wakeup_listener.py actions/*.py core/prompt.txt memory/*.py
mobile/android-direct/*.java mobile/android-direct/AndroidManifest.xml mobile/android-direct/build.py
mobile/assets/icon.png Dex.spec requirements.txt .gitignore build_public.py Setup.cs README.md tests/test_*.py""".split()
files = [p.relative_to(ROOT) for pattern in patterns for p in ROOT.glob(pattern)]
with zipfile.ZipFile(out / "Dex-Source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for p in files:
        (src/p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/p, src/p)
        archive.write(src/p, p.as_posix())
if "--source" in sys.argv:
    sys.exit()
def run(*args):
    subprocess.run(args, cwd=src, check=True)
if "--package" not in sys.argv:
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "Dex.spec")

app = src / "dist/Dex"
if "--package" not in sys.argv:
    subprocess.run([sys.executable, "mobile/android-direct/build.py"], cwd=ROOT, check=True)
shutil.copyfile(ROOT/"mobile/Dex.apk", app/"Dex.apk")
shutil.copyfile(app/"Dex.apk", out/"Dex.apk")
(app/"core").mkdir(exist_ok=True)
shutil.copyfile(src/"core/prompt.txt",app/"core/prompt.txt")
payload = ROOT/"build/payload.zip"
with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
    for p in [app/"Dex.exe",app/"Dex.apk",app/"core/prompt.txt",*(app/"_internal").rglob("*")]:
        if p.is_file():
            z.write(p, p.relative_to(app).as_posix())
compiler = Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
run(compiler,"/nologo","/target:winexe","/platform:x64","/codepage:65001",
    "/r:System.IO.Compression.dll","/r:System.IO.Compression.FileSystem.dll",
    "/resource:"+str(payload)+",payload","/out:"+str(out/"Dex-Setup.exe"),"Setup.cs")
