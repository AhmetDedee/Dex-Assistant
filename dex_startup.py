"""Manage only Dex's shortcut in the signed-in user's Startup folder."""
from pathlib import Path
import sys
from app_paths import APP_DIR


def executable():
    return Path(sys.executable) if getattr(sys,"frozen",False) else APP_DIR/"dist"/"Dex"/"Dex.exe"


def shortcut():
    from win32com.client import Dispatch
    shell = Dispatch("WScript.Shell")
    path = Path(shell.SpecialFolders("Startup")) / "Dex.lnk"
    return path, shell.CreateShortcut(str(path))


def enabled():
    path,link = shortcut()
    return path.exists() and Path(link.TargetPath)==executable()


def configure(enable):
    path,link = shortcut()
    target = executable()
    if path.exists() and Path(link.TargetPath)!=target:
        raise OSError("Başlangıçta başka bir Dex kısayolu var.")
    if enable:
        if not target.is_file():
            raise FileNotFoundError("Dex.exe bulunamadı.")
        link.TargetPath = str(target)
        link.WorkingDirectory = str(target.parent)
        link.IconLocation = str(target)+",0"
        link.Description = "Dex masaüstü asistanı"
        link.Save()
    else:
        path.unlink(missing_ok=True)
    if enabled()!=enable:
        raise OSError("Başlangıç tercihi doğrulanamadı.")
