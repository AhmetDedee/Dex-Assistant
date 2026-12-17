from datetime import date, datetime
import pytest
from actions import prayer_times as pt, weather
from actions.location import Place
from ui import DexUI


def test_calendar_requires_matching_station_and_day():
    cells = ["15 Aralık 2026 Salı","6 Recep","06:38","08:10","13:00","15:20","17:40","19:07"]
    page = "<title>Kocaeli Namaz Vakitleri</title><tr>"+"".join(f"<td>{v}</td>" for v in cells)+"</tr>"
    day = date(2026,12,15)
    assert pt._parse(page,"Kocaeli",day)["isha"]=="19:07"
    with pytest.raises(ValueError):
        pt._parse(page,"İstanbul",day)
    with pytest.raises(ValueError):
        pt._parse(page,"Kocaeli",date(2026,12,16))
    with pytest.raises(ValueError):
        pt._parse(page.replace("13:00","13:60"),"Kocaeli",day)


def test_district_priority(monkeypatch):
    data = {"sehirler/2":[dict(SehirAdi="KOCAELİ",SehirID="551")],
            "ilceler/551":[dict(IlceAdi="KOCAELİ",IlceID="9654"),dict(IlceAdi="GEBZE",IlceID="9651")]}
    monkeypatch.setattr(pt,"_list",data.get)
    assert pt._station("Kocaeli / Gebze")==("9651","Gebze")
    assert pt._station("Kocaeli / İzmit")==("9654","Kocaeli")


def test_weather_coordinates_and_age(monkeypatch):
    values = dict(time=datetime.now().timestamp(),weather_code=45,temperature_2m=4,
                  apparent_temperature=2,relative_humidity_2m=89)
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"current":values}
    def fetch(url,params,timeout):
        assert (params["latitude"],params["longitude"])==(40.76,29.93)
        return Response()
    monkeypatch.setattr(weather.requests,"get",fetch)
    place = Place("Türkiye","Kocaeli","İzmit",40.76,29.93,"Windows")
    assert weather.weather_card(place)["condition"]=="Sisli"
    values["time"]-=7200
    with pytest.raises(ValueError):
        weather.weather_card(place)


def test_old_day_hidden_and_local_mode_no_refresh():
    ui = object.__new__(DexUI)
    ui.local_only = False
    ui._prayer_data = {"day":date(2000,1,1),"imsak":"06:01"}
    labels = []
    class Canvas:
        def create_text(self,*args,**kw): labels.append(kw["text"])
    ui._draw_daily(Canvas(),"prayers",0,0,300,250,"green","white")
    assert labels==["Vakitler yükleniyor…"]
    ui.local_only = True
    ui._kick_brief_refresh()


@pytest.mark.parametrize("clock,active,following,minutes",[
    ("00:00","isha","imsak",400),
    ("06:39","isha","imsak",1),
    ("06:40","imsak","dhuhr",381),
    ("08:11","sunrise","dhuhr",290),
    ("13:01","dhuhr","asr",139),
    ("15:20","asr","maghrib",141),
    ("17:41","maghrib","isha",86),
    ("19:07","isha","imsak",694),
    ("23:59","isha","imsak",402),
])
def test_current_interval_and_next_adhan(clock,active,following,minutes):
    values=dict(imsak="06:40",sunrise="08:11",dhuhr="13:01",asr="15:20",
                maghrib="17:41",isha="19:07",next_imsak="06:41")
    now=datetime.fromisoformat("2026-12-17T"+clock)
    assert pt.prayer_progress(values,now)==(active,following,minutes)


def test_windows_location_and_temporary_loss(monkeypatch,tmp_path):
    import actions.location as loc
    from types import SimpleNamespace
    monkeypatch.setattr(loc,"_LOCATION_CACHE_FILE",tmp_path/"test.json")
    monkeypatch.setattr(loc,"_location_cache",None)
    monkeypatch.setattr(loc,"_location_cache_time",0)
    monkeypatch.setattr(loc.subprocess,"run",lambda *a,**kw:SimpleNamespace(stdout="40.1234,29.5641,149,WiFi"))
    monkeypatch.setattr(loc,"_reverse_geocode",lambda a,b:Place("Türkiye","Kocaeli","Başiskele",a,b,"Windows"))
    monkeypatch.setattr(loc,"_ip_place",lambda:pytest.fail("Do not override Wi-Fi with IP"))
    assert loc.current_place().label=="Türkiye / Kocaeli / Başiskele"
    monkeypatch.setattr(loc,"_detect_location_from_windows",lambda:None)
    assert loc.current_place(True).district=="Başiskele"
