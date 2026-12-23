#!/usr/bin/env python3
"""
Daily updater for Vienna Ski & Cross-Country Dashboard (index.html v3.4).
Updates dates in I18N and live daytime (08:00-16:00) weather forecast
from Open-Meteo for BOTH Downhill (DATA_DL, 13 resorts) and
Cross-Country (DATA_XC, 12 trails).
"""

import json
import re
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

INDEX_FILE = "index.html"
TZ = ZoneInfo("Europe/Vienna")

# Coordinates (lat, lon) for all 13 Downhill resorts (DATA_DL)
RESORT_COORDS_DL = {
    "corona": (47.5831, 16.0133),
    "moenich": (47.5303, 16.0342),
    "stuhleck": (47.5906, 15.7928),
    "zauberberg": (47.6303, 15.8300),
    "annaberg": (47.8711, 15.3742),
    "puchberg": (47.7867, 15.9089),
    "brunnalm": (47.6192, 15.4422),
    "hauereck": (47.4847, 15.7219),
    "niederalpl": (47.6694, 15.3822),
    "gemeindealpe": (47.8139, 15.2917),
    "buergeralpe": (47.7836, 15.3175),
    "lackenhof": (47.8764, 15.1619),
    "hochkar": (47.7167, 14.9167),
}

# Coordinates (lat, lon) for all 12 Cross-Country trails (DATA_XC)
RESORT_COORDS_XC = {
    "wechsel": (47.5653, 15.9681),      # Steyersberger Schwaig
    "feistritz": (47.5719, 15.8644),    # Feistritzsattel
    "rax": (47.6736, 15.7208),          # Preiner Gscheid
    "hohewand": (47.8294, 16.0506),     # Hohe Wand Naturpark
    "puchberg_xc": (47.7897, 15.9092),  # Puchberg am Schneeberg
    "moenich_xc": (47.5303, 16.0342),   # Mönichkirchen
    "corona_xc": (47.5831, 16.0133),    # St. Corona / Wexl Trails
    "staegyd": (47.8506, 15.5608),      # St. Aegyd am Neuwalde
    "annaberg_xc": (47.8711, 15.3742),  # Annaberg / Joachimsberg
    "mariazell_xc": (47.7867, 15.2800), # Erlaufsee / Mariazell
    "hochreit": (47.7478, 14.8925),     # Hochreit (Göstling)
    "lackenhof_xc": (47.8764, 15.1619), # Lackenhof am Ötscher
}

ALL_COORDS = {**RESORT_COORDS_DL, **RESORT_COORDS_XC}

RU_WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
RU_MONTHS = ["", "января", "февраля", "марта", "апреля", "мая", "июня",
             "июля", "августа", "сентября", "октября", "ноября", "декабря"]

def wmo_to_icon_ru_en(code: int):
    if code == 0:
        return "☀️", "ясно", "clear"
    if code in (1, 2):
        return "⛅", "облачно", "partly cloudy"
    if code == 3:
        return "☁️", "пасмурно", "cloudy"
    if code in (45, 48):
        return "🌫️", "туман", "fog"
    if code in (71, 73, 75, 77, 85, 86):
        return "🌨️", "снег", "snow"
    if code in (51, 53, 55, 61, 63, 65, 80, 81, 82):
        return "🌧️", "дождь", "rain"
    return "☁️", "облачно", "cloudy"

def fetch_weather(lat: float, lon: float, today_iso: str):
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        f"&hourly=temperature_2m,weathercode,windspeed_10m"
        f"&timezone=Europe%2FVienna"
        f"&start_date={today_iso}&end_date={today_iso}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "vienna-ski-dashboard/3.4"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    hourly = data["hourly"]
    times = hourly["time"]
    temps = hourly["temperature_2m"]
    codes = hourly["weathercode"]
    winds = hourly["windspeed_10m"]

    target_hours = ["08:00", "10:00", "12:00", "14:00", "16:00"]
    slots = []
    t_list, w_list, c_list = [], [], []
    for hr in target_hours:
        key = f"{today_iso}T{hr}"
        if key in times:
            idx = times.index(key)
            t = round(temps[idx])
            w = round(winds[idx])
            c = int(codes[idx])
            ic, _, _ = wmo_to_icon_ru_en(c)
            slots.append([hr, ic, t, w])
            t_list.append(t)
            w_list.append(w)
            c_list.append(c)

    if not slots:
        return None, None, None

    t_min, t_max = min(t_list), max(t_list)
    w_avg = round(sum(w_list) / len(w_list))
    main_code = max(set(c_list), key=c_list.count)
    main_ic, desc_ru, desc_en = wmo_to_icon_ru_en(main_code)

    wx_ru = f"{main_ic} {t_min}…{t_max}°C · {desc_ru}, ~{w_avg} км/ч"
    wx_en = f"{main_ic} {t_min}…{t_max}°C · {desc_en}, ~{w_avg} km/h"
    return slots, wx_ru, wx_en

def update_item_weather(html: str, item_id: str, slots, wx_ru: str, wx_en: str) -> str:
    slots_js = json.dumps(slots, ensure_ascii=False)
    wx_js = f'wx:{{ru:{json.dumps(wx_ru, ensure_ascii=False)},en:{json.dumps(wx_en, ensure_ascii=False)}}}'
    pattern = re.compile(
        rf'(\{{id:"{re.escape(item_id)}".*?)(wx:\{{ru:"[^"]*",en:"[^"]*"\}})(,\s*wxSlots:\[\[.*?\]\])',
        re.DOTALL
    )
    return pattern.sub(rf'\1{wx_js},\n   wxSlots:{slots_js}', html, count=1)

def main():
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}"
    en_date = now.strftime("%A, %B %-d, %Y")

    with open(INDEX_FILE, "r", encoding="utf-8") as f:
        html = f.read()

    # Update date in <title> and I18N
    html = re.sub(r'— v3\.4 \(\d{4}-\d{2}-\d{2}\)', f'— v3.4 ({today_iso})', html)
    html = re.sub(
        r'upd:\s*"Обновлено:[^"]*"',
        f'upd: "Обновлено: {ru_date} · v3.4 (единый дашборд)"',
        html
    )
    html = re.sub(
        r'upd:\s*"Updated:[^"]*"',
        f'upd: "Updated: {en_date} · v3.4 (unified dashboard)"',
        html
    )

    updated_count = 0
    for item_id, (lat, lon) in ALL_COORDS.items():
        try:
            slots, wx_ru, wx_en = fetch_weather(lat, lon, today_iso)
            if slots:
                new_html = update_item_weather(html, item_id, slots, wx_ru, wx_en)
                if new_html != html:
                    html = new_html
                    updated_count += 1
                print(f"[OK] {item_id}: {wx_en}")
        except Exception as e:
            print(f"[WARN] Failed {item_id}: {e}")

    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Done. Updated {updated_count}/{len(ALL_COORDS)} locations for {today_iso}.")

if __name__ == "__main__":
    main()
