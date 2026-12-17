import datetime
import html
import json
import re
import threading
from functools import lru_cache
import requests
from app_paths import APP_DIR
from actions.location import norm, current_place

MONTHS = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()
NAMES = dict(imsak="İmsak", sunrise="Güneş", dhuhr="Öğle", asr="İkindi", maghrib="Akşam", isha="Yatsı")
_PRAYER_CACHE_FILE = APP_DIR / "memory" / "prayer_times.json"
_lock = threading.Lock()


def get_current_location():
    place = current_place()
    return " / ".join(filter(None,(place.city,place.district))), place.country


@lru_cache(maxsize=32)
def _list(path):
    r = requests.get("https://ezanvakti.emushaf.net/"+path,timeout=6)
    r.raise_for_status()
    return r.json()


def _station(location):
    city,_,district = location.partition(" / ")
    province = next(x for x in _list("sehirler/2") if norm(x["SehirAdi"])==norm(city))
    options = _list("ilceler/"+province["SehirID"])
    for name in (district,city):
        for x in options:
            if norm(x["IlceAdi"])==norm(name):
                return x["IlceID"],name
    raise ValueError("Takvim bulunamadı")


def _parse(page,station,day):
    header = re.search(r"<title>(.*?)</title>",page,re.S)
    if not header:
        raise ValueError("Takvim başlığı eksik")
    title = html.unescape(header[1])
    if not norm(title).startswith(norm(station)+" namaz"):
        raise ValueError("Konum eşleşmedi")
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>",page,re.S):
        cells = [html.unescape(x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>",row,re.S)]
        if len(cells)<8 or cells[0].lstrip("0").split()[:3]!=[str(day.day),MONTHS[day.month-1],str(day.year)]:
            continue
        values = cells[2:8]
        if all(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",x) for x in values) and values==sorted(set(values)):
            return dict(zip(NAMES,values),station=station)
    raise ValueError("Gün eşleşmedi")


def _write_prayer_cache(day,city,country,times):
    file = _PRAYER_CACHE_FILE
    file.parent.mkdir(exist_ok=True)
    file.write_text(json.dumps([day.isoformat(),city,country,times]),encoding="utf8")


def get_prayer_times(day=None,place=None):
    today = datetime.date.today()
    day = day or today
    try:
        city,country = get_current_location() if place is None else (" / ".join(filter(None,(place.city,place.district))),place.country)
        if norm(country) not in ("tr","turkiye","turkey"):
            return {"error":"Türkiye takvimi kullanılamıyor."}
        with _lock:
            cached = None
            try:
                date,name,region,values = json.loads(_PRAYER_CACHE_FILE.read_text(encoding="utf8"))
                if (date,name,region)==(day.isoformat(),city,country) and all(values.get(k) for k in NAMES):
                    cached = dict(values,city=city)
                    if (values.get("next_imsak") or not values.get("station")) and datetime.datetime.now().timestamp()-_PRAYER_CACHE_FILE.stat().st_mtime < 1800:
                        return cached
            except (OSError,ValueError,TypeError,AttributeError):
                pass
            try:
                code,station = _station(city)
                slug = norm(station).replace(" ","-")
                r = requests.get(f"https://namazvakitleri.diyanet.gov.tr/tr-TR/{code}/{slug}-icin-namaz-vakti",timeout=9)
                r.raise_for_status()
                data = _parse(r.text,station,day)
                if day==today:
                    try:
                        tomorrow = _parse(r.text,station,day+datetime.timedelta(days=1))
                        data["next_imsak"] = tomorrow["imsak"]
                    except ValueError:
                        pass
            except (requests.RequestException,ValueError,KeyError,TypeError,StopIteration):
                if cached:
                    return dict(cached,saved=True)
                raise
            if day==today:
                try:
                    _write_prayer_cache(day,city,country,data)
                except OSError:
                    pass
            return dict(data,city=city)
    except requests.RequestException:
        return {"error":"Namaz saatleri için internet bağlantısı gerekli."}
    except (ValueError,KeyError,TypeError,StopIteration):
        return {"error":"Vakitler doğrulanamadı."}


def format_prayer_times_display():
    data = get_prayer_times()
    if "error" in data:
        return [data["error"]]
    return [data.get("station",data["city"])] + [f"{label}: {data[k]}" for k,label in NAMES.items()]

def prayer_progress(data,now):
    """Highlight the current interval. Sunrise ends morning prayer but is not an adhan."""
    clock = now.strftime("%H:%M")
    active = next((k for k in reversed(NAMES) if data[k]<=clock),"isha")
    upcoming = next((k for k in NAMES if k!="sunrise" and data[k]>clock),None)
    target = data[upcoming] if upcoming else data.get("next_imsak")
    if not target:
        return active,"imsak",None
    hour,minute = map(int,target.split(":"))
    remaining = (hour-now.hour)*60+minute-now.minute+(0 if upcoming else 1440)
    return active,upcoming or "imsak",remaining
