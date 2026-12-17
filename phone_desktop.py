"""Allowed phone actions in the current Windows user session."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import threading
import time
import winreg

import psutil

from actions.location import norm

# Match installed Start menu items. Never use client input as a program path.
APPS = {
    "Opera GX": ("Opera GX tarayıcı","Opera GX Browser","Opera GX"),
    "Opera": ("Opera tarayıcı","Opera Browser","Opera"),
    "Valorant": ("VALORANT",),
    "Epic Games Launcher": ("Epic Games Launcher",),
    "Chrome": ("Google Chrome",),
    "Edge": ("Microsoft Edge",),
    "Firefox": ("Firefox","Mozilla Firefox"),
    "Spotify": ("Spotify","Spotify Music"),
    "WhatsApp": ("WhatsApp",),
    "Discord": ("Discord",),
    "Telegram": ("Telegram Desktop","Telegram"),
    "Steam": ("Steam",),
    "VS Code": ("Visual Studio Code",),
    "Word": ("Word","Microsoft Word"),
    "Excel": ("Excel","Microsoft Excel"),
    "PowerPoint": ("PowerPoint","Microsoft PowerPoint"),
    "Not Defteri": ("Not Defteri","Notepad"),
    "Hesap Makinesi": ("Hesap Makinesi","Calculator"),
    "Dosya Gezgini": ("Dosya Gezgini","File Explorer"),
    "Paint": ("Paint",),
}
# Only hide tiles. Existing voice and text commands still work.
HIDDEN_TILES = {"Excel","Not Defteri","Paint","Hesap Makinesi","Firefox","Chrome"}
GAME_LINKS = {
    "Valorant": Path("Riot Games")/"VALORANT.lnk",
    "Epic Games Launcher": Path("Epic Games Launcher.lnk"),
}


def game_links():
    from win32com.shell import shell, shellcon
    links = {}
    for location in (shellcon.CSIDL_COMMON_PROGRAMS, shellcon.CSIDL_PROGRAMS):
        folder = Path(shell.SHGetFolderPath(0,location,0,0))
        for name,relative in GAME_LINKS.items():
            path = folder/relative
            if path.is_file():
                links.setdefault(name,path)
    return links


def visible_apps():
    labels = {"Epic Games Launcher": "Epic Games"}
    return [labels.get(name,name) for name in installed() if name not in HIDDEN_TILES]


_cache = {}
_refresh_at = 0
_guard = threading.Lock()


def installed():
    global _cache,_refresh_at
    with _guard:
        if time.monotonic() < _refresh_at:
            return dict(_cache)
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            folder = win32com.client.Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
            entries = {norm(item.Name):item.Path for item in folder.Items()}
            found = {}
            links = game_links()
            for key,labels in APPS.items():
                if key in links:
                    found[key] = links[key]
                    continue
                for name in labels:
                    path = entries.get(norm(name))
                    if path and not any(x in path for x in ("/",chr(92),":")):
                        found[key] = path
                        break
            _cache = found
            _refresh_at = time.monotonic()+300
            return dict(found)
        except (pythoncom.com_error,AttributeError):
            return dict(_cache)
        finally:
            pythoncom.CoUninitialize()


def app_name(query):
    key = norm(query).strip(" .!?")
    for name,labels in APPS.items():
        if key in (norm(x) for x in (name,*labels)):
            return name
    return {"epic":"Epic Games Launcher","epic games":"Epic Games Launcher","vscode":"VS Code","visual studio":"VS Code","notlar":"Not Defteri"}.get(key)


def parse(text):
    value = norm(text.replace("’","'")).strip(" .!?")
    value = re.sub(r"^(?:dex[, ]+)?(?:lutfen )?","",value)
    if value in ("bilgisayari ac","pc ac","ekrani ac","ekrani uyandir","bilgisayari uyandir","kilidi ac","bilgisayarin kilidini ac"):
        return "wake",""
    if value in ("bilgisayari kilitle","ekrani kilitle","pc kilitle"):
        return "lock",""
    match = re.fullmatch(r"(.+?) (?:ac|baslat|calistir)(?: misin)?",value)
    if match:
        name = re.sub(r"(?: uygulamasini| tarayicisini|[']?[ny]?[iu])$","",match[1])
        known = app_name(match[1]) or app_name(name)
        if known:
            return "app",known
    return None


def launch(text):
    name = app_name(text)
    if not name:
        return "Listeden bir uygulama seç."
    apps = installed()
    if name=="Opera" and name not in apps:
        name = "Opera GX"
    if name not in apps:
        return f"{name} Başlat menüsünde bulunamadı."
    try:
        target = apps[name]
        if isinstance(target,Path):
            os.startfile(str(target))
        else:
            os.startfile("shell:AppsFolder"+chr(92)+target)
    except OSError:
        return f"{name} başlatılamadı."
    return f"{name} için açma isteği Windows’a gönderildi."


def session_status():
    user = ctypes.windll.user32
    user.OpenInputDesktop.restype = wintypes.HANDLE
    handle = user.OpenInputDesktop(0,False,1)
    if not handle:
        return "Kilitli veya korumalı ekran"
    try:
        desktop = ctypes.create_unicode_buffer(256)
        ok = user.GetUserObjectInformationW(wintypes.HANDLE(handle),2,desktop,ctypes.sizeof(desktop),None)
        return "Oturum açık" if ok and desktop.value.lower()=="default" else "Korumalı ekran"
    finally:
        user.CloseDesktop(wintypes.HANDLE(handle))


def desktop_info():
    battery = psutil.sensors_battery()
    result = {"session":session_status(),"ram":round(psutil.virtual_memory().percent),
              "battery":round(battery.percent) if battery else None}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SYSTEM\CurrentControlSet\Control\Terminal Server") as k:
            result["rdp"] = winreg.QueryValueEx(k,"fDenyTSConnections")[0]==0
    except OSError:
        result["rdp"] = False
    return result


def wake():
    ctypes.windll.kernel32.SetThreadExecutionState(2)
    return "Ekrana uyandırma isteği gönderildi. "+session_status()+". Kilitliyse Windows hesabınla giriş yap."


def lock():
    return "Kilit isteği gönderildi." if ctypes.windll.user32.LockWorkStation() else "Oturum kilitlenemedi."
