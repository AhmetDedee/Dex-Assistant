"""Bir sonraki ezanın saatini hesaplar. Vakit çıkışı uyarıları prayer_alert modülündedir."""

from __future__ import annotations

from datetime import datetime, date, timedelta
from typing import Optional, Tuple
from actions.prayer_times import get_prayer_times


def _fetch_prayer_times_for_date(target_date):
    data = get_prayer_times(target_date)
    if "error" in data:
        return {}
    return dict(zip(("sabah","ogle","ikindi","aksam","yatsi"),
                    (data[k] for k in ("imsak","dhuhr","asr","maghrib","isha"))))


def get_prayer_times_today():
    return _fetch_prayer_times_for_date(date.today())


def get_next_prayer_info() -> Optional[Tuple[str, datetime, int]]:
    """Şimdiki zamana göre bir sonraki namaza kaç dakika kaldığını döndürür."""
    prayer_times = get_prayer_times_today()
    if not prayer_times:
        return None

    prayer_order = ['sabah', 'ogle', 'ikindi', 'aksam', 'yatsi']
    now = datetime.now()

    for prayer_name in prayer_order:
        prayer_time_str = prayer_times.get(prayer_name)
        prayer_dt = time_str_to_datetime(prayer_time_str, now)
        if prayer_dt and prayer_dt > now:
            minutes_until = max(0, int((prayer_dt - now).total_seconds() / 60))
            return prayer_name, prayer_dt, minutes_until

    # Bugünün kalan namazı yoksa yarının sabah namazını al
    tomorrow = now.date() + timedelta(days=1)
    tomorrow_times = _fetch_prayer_times_for_date(tomorrow)
    if tomorrow_times and tomorrow_times.get('sabah'):
        prayer_dt = time_str_to_datetime(tomorrow_times['sabah'], datetime.combine(tomorrow, datetime.min.time()))
        if prayer_dt:
            minutes_until = max(0, int((prayer_dt - now).total_seconds() / 60))
            return 'sabah', prayer_dt, minutes_until

    return None


def get_next_prayer_message() -> str:
    """Kullanıcıya bir sonraki ezanın kaç dakika sonra olduğunu söyleyen mesaj döndürür."""
    next_info = get_next_prayer_info()
    if not next_info:
        return "Bir sonraki namaz saati bulunamadı."

    prayer_name, prayer_dt, minutes_until = next_info
    prayer_names = {
        'sabah': 'Sabah',
        'ogle': 'Öğle',
        'ikindi': 'İkindi',
        'aksam': 'Akşam',
        'yatsi': 'Yatsı'
    }
    prayer_display = prayer_names.get(prayer_name, prayer_name)
    time_str = prayer_dt.strftime('%H:%M')
    return f"Bir sonraki ezan {prayer_display} namazı için. Şu anki saate göre {minutes_until} dakika sonra, saat {time_str}."


def time_str_to_datetime(time_str: str, date: datetime = None) -> Optional[datetime]:
    """
    "HH:MM" formatındaki zamanı datetime'a çevir.
    
    Args:
        time_str: "16:30" formatı
        date: Hangi tarih için (default: bugün)
    
    Returns:
        datetime object veya None
    """
    if not date:
        date = datetime.now()
    
    try:
        hour, minute = map(int, time_str.split(':'))
        return date.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except (ValueError, AttributeError):
        return None
