"""Build the personal APK with JDK 17 + Android 35 tools under build/android-tools."""
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import zipfile

import win32crypt

src = Path(__file__).resolve().parent
root = src.parents[1]
tools = root/"build/android-tools"
jdk = next((tools/"jdk").glob("jdk-17*/bin"))
sdk = tools/"sdk/android-35/android.jar"
bt = tools/"tools/android-15"
out = root/"build/phone-apk"
keys = root/"mobile/.signing"
for part in ("classes","dex","res/drawable-nodpi"):
    (out/part).mkdir(exist_ok=True,parents=True)
keys.mkdir(exist_ok=True)
shutil.copyfile(src.parent/"assets/icon.png",out/"res/drawable-nodpi/icon.png")

def run(*args,**opts):
    subprocess.run([str(a) for a in args],cwd=out,check=True,**opts)

run(bt/"aapt2.exe","compile","--dir","res","-o","res.zip")
run(bt/"aapt2.exe","link","-I",sdk,"--manifest",src/"AndroidManifest.xml","-o","base.apk","res.zip")
run(jdk/"javac.exe","-encoding","UTF-8","--release","8","-classpath",sdk,
    "-d","classes",src/"MainActivity.java")
run(jdk/"jar.exe","cf","program.jar","-C","classes",".")
run(jdk/"java.exe","-cp",bt/"lib/d8.jar","com.android.tools.r8.D8","--min-api","26","--lib",sdk,"--output","dex","program.jar")
with zipfile.ZipFile(out/"base.apk","a") as z:
    z.write(out/"dex/classes.dex","classes.dex")
run(bt/"zipalign.exe","-P","16","-f","4","base.apk","aligned.apk")
store=keys/"dex.p12"
password=keys/"password.dpapi"
if not password.exists():
    if store.exists():
        raise RuntimeError("Signing credentials missing")
    password.write_bytes(win32crypt.CryptProtectData(secrets.token_hex(32).encode(),"Dex signing",None,None,None,1))
env=dict(os.environ,DEX_SIGN=win32crypt.CryptUnprotectData(password.read_bytes(),None,None,None,1)[1].decode())
if not store.exists():
    run(jdk/"keytool.exe","-genkeypair","-alias","dex","-keyalg","RSA","-keysize","3072","-validity","10000",
        "-keystore",store,"-storetype","PKCS12","-storepass:env","DEX_SIGN","-dname","CN=Dex Personal",env=env)
signer=[jdk/"java.exe","-jar",bt/"lib/apksigner.jar"]
run(*signer,"sign","--ks",store,"--ks-pass","env:DEX_SIGN","--out","Dex.apk","aligned.apk",env=env)
run(*signer,"verify","--verbose","Dex.apk")
run(bt/"zipalign.exe","-c","-P","16","4","Dex.apk")
shutil.copyfile(out/"Dex.apk",src.parent/"Dex.apk")
