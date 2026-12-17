"""Windows location lookup for weather and prayer times."""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time

import requests

from app_config import get_app_config_value


_LOCATION_CACHE_TTL = 5 * 60
_location_cache = None
_location_cache_time = 0.0
_location_lock = threading.Lock()


def _detect_location_from_windows():
    if os.name != "nt":
        return None

    script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Devices.Geolocation.Geolocator,Windows.Devices.Geolocation,ContentType=WindowsRuntime]
$type=[Windows.Devices.Geolocation.Geoposition,Windows.Devices.Geolocation,ContentType=WindowsRuntime]
$g=[Windows.Devices.Geolocation.Geolocator]::new()
$g.DesiredAccuracyInMeters=100
$op=$g.GetGeopositionAsync([TimeSpan]::FromMinutes(5),[TimeSpan]::FromSeconds(12))
$m=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1} | Select-Object -First 1
$t=$m.MakeGenericMethod($type).Invoke($null,@($op))
$coord=$t.GetAwaiter().GetResult().Coordinate
$c=[Globalization.CultureInfo]::InvariantCulture
$p=$coord.Point.Position
[Console]::WriteLine($p.Latitude.ToString($c)+","+$p.Longitude.ToString($c)+","+$coord.Accuracy.ToString($c)+","+$coord.PositionSource)
"""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=17,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        for line in reversed(result.stdout.splitlines()):
            parts = line.split(",")
            if len(parts)!=4:
                continue
            lat,lon,accuracy = map(float,parts[:3])
            if parts[3] not in ("WiFi","Satellite","Cellular","GNSS") or not 0<=accuracy<=3000:
                continue
            place = _reverse_geocode(round(lat,3),round(lon,3))
            return Place(place.country,place.city,place.district,place.lat,place.lon,
                         f"Windows · ±{accuracy:.0f} m")
    except Exception:
        pass
    return None


from dataclasses import dataclass
from pathlib import Path
from app_paths import APP_DIR
import json
import unicodedata

_LOCATION_CACHE_FILE = APP_DIR / "memory" / "location.json"


def norm(value):
    return unicodedata.normalize("NFKD", value.lower().replace("ı","i")).encode("ascii","ignore").decode().strip()


@dataclass(frozen=True)
class Place:
    country: str
    city: str
    district: str
    lat: float
    lon: float
    source: str

    @property
    def label(self):
        return " / ".join((self.country, self.city, self.district or "İlçe belirsiz"))


def _reverse_geocode(latitude, longitude):
    r = requests.get("https://nominatim.openstreetmap.org/reverse",
        params={"format":"jsonv2","lat":latitude,"lon":longitude,"zoom":12},
        headers={"User-Agent":"DexDesktop/3.0","Accept-Language":"tr"}, timeout=6)
    r.raise_for_status()
    a = r.json()["address"]
    city = a.get("province") or a.get("state") or a["city"]
    district = next((a[k] for k in ("county","town","city_district","city","municipality")
                     if a.get(k) and norm(a[k]) != norm(city)), "")
    return Place(a["country"],city,district,latitude,longitude,"Windows")


def _ip_place():
    for url in ("https://ipinfo.io/json","https://ipapi.co/json/","https://ipwho.is/"):
        try:
            r = requests.get(url, timeout=5)
            r.raise_for_status()
            a = r.json()
            country = a.get("country_code") or a["country"]
            city = a.get("region") or a["city"]
            district = a["city"] if norm(city) != norm(a["city"]) else ""
            lat,lon = a["loc"].split(",") if "loc" in a else (a["latitude"],a["longitude"])
            return Place("Türkiye" if country=="TR" else a.get("country_name",country),
                         city,district,float(lat),float(lon),"Yaklaşık · IP")
        except (ValueError,TypeError,KeyError,requests.RequestException):
            continue
    raise ValueError("Konum bulunamadı")


def _has_network_route():
    import socket
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.connect(("1.1.1.1",443))
            return True
    except OSError:
        return False


def _write_persistent_location(city,country):
    _LOCATION_CACHE_FILE.parent.mkdir(exist_ok=True)
    _LOCATION_CACHE_FILE.write_text(json.dumps([city,country]),encoding="utf8")


def current_place(force_refresh=False):
    global _location_cache, _location_cache_time
    with _location_lock:
        if not force_refresh and _location_cache and time.monotonic()-_location_cache_time < (_LOCATION_CACHE_TTL if _location_cache.source.startswith("Windows") else 60):
            return _location_cache
        place = _detect_location_from_windows()
        if not place:
            if (_location_cache and _location_cache.source.startswith("Windows")
                    and time.monotonic()-_location_cache_time < 3600):
                last = _location_cache
                return Place(last.country,last.city,last.district,last.lat,last.lon,"Son Windows konumu")
            place = _ip_place()
        _location_cache = place
        _location_cache_time = time.monotonic()
        try:
            _write_persistent_location(place.city,"Turkey" if place.country=="Türkiye" else place.country)
        except OSError:
            pass
        return place


def get_current_location(force_refresh=False):
    if _has_network_route():
        place = current_place(force_refresh)
        return place.city, "Turkey" if place.country=="Türkiye" else place.country
    try:
        return tuple(json.loads(_LOCATION_CACHE_FILE.read_text(encoding="utf8")))
    except (OSError,ValueError):
        return "Istanbul","Turkey"
