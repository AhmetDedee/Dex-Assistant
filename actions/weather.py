from datetime import datetime, timezone
import requests
from actions.location import Place, current_place, norm

CODES = {0:"Açık",1:"Az bulutlu",2:"Parçalı bulutlu",3:"Kapalı",45:"Sisli",48:"Kırağılı sis",
         51:"Hafif çisenti",53:"Çisenti",55:"Yoğun çisenti",56:"Donan çisenti",57:"Donan çisenti",
         61:"Hafif yağmurlu",63:"Yağmurlu",65:"Kuvvetli yağmur",66:"Donan yağmur",67:"Donan yağmur",
         71:"Hafif kar",73:"Kar yağışlı",75:"Yoğun kar",77:"Kar taneleri",80:"Hafif sağanak",
         81:"Sağanak",82:"Şiddetli sağanak",85:"Kar sağanağı",86:"Kar sağanağı",
         95:"Gök gürültülü",96:"Dolu ve fırtına",99:"Dolu ve fırtına"}


def weather_card(place):
    r = requests.get("https://api.open-meteo.com/v1/forecast",
        params={"latitude":place.lat,"longitude":place.lon,"timeformat":"unixtime",
                "current":"temperature_2m,apparent_temperature,relative_humidity_2m,weather_code"},timeout=8)
    r.raise_for_status()
    a = r.json()["current"]
    stamp = datetime.fromtimestamp(a["time"])
    if abs((datetime.now()-stamp).total_seconds()) > 3600:
        raise ValueError("Eski veri")
    return dict(place=place.label,source=place.source,stamp=stamp,
                temp=f"{a['temperature_2m']:.0f}°C",feel=f"{a['apparent_temperature']:.0f}°",
                humidity=f"%{a['relative_humidity_2m']}",condition=CODES.get(a["weather_code"],"Durum belirsiz"))


def get_weather_summary(location=None):
    try:
        if location:
            name = "İzmit" if norm(location)=="kocaeli" else location
            r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                             params={"name":name,"language":"tr"},timeout=6)
            r.raise_for_status()
            results = r.json()["results"]
            a = next((x for x in results if x.get("country_code")=="TR" and norm(x["name"])==norm(name)),results[0])
            place = Place(a["country"],a.get("admin1",name),a.get("admin2",""),a["latitude"],a["longitude"],"Arama")
        else:
            place = current_place()
        w = weather_card(place)
        return f"{place.label} {w['temp']}, {w['condition']}. Hissedilen {w['feel']}, nem {w['humidity']}."
    except (ValueError,TypeError,KeyError,IndexError,requests.RequestException):
        return "Hava durumu alınamadı."
