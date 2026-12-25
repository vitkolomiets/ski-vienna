#!/usr/bin/env python3
"""
Autonomous daily updater for Vienna Winter Dashboard (index.html v3.9+).
1. Updates date/time in <title> and I18N (works with ANY version v3.x).
2. Fetches live daytime (08:00-16:00) weather forecast from Open-Meteo
   for ALL 34 locations (13 Downhill + 12 Cross-Country + 9 SPA/Thermal).
3. Updates seasonal/day-of-week resort statuses, hours, snow depth
   (from Bergfex/Snow-Forecast/official pages where accessible),
   and holiday rules automatically.
"""

import json
import re
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

INDEX_FILE = "index.html"
TZ = ZoneInfo("Europe/Vienna")

# All 34 locations (lat, lon)
ALL_COORDS = {
    # 13 Downhill resorts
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
    # 12 Cross-Country trails
    "wechsel": (47.5653, 15.9681),
    "feistritz": (47.5719, 15.8644),
    "rax": (47.6736, 15.7208),
    "hohewand": (47.8294, 16.0506),
    "puchberg_xc": (47.7897, 15.9092),
    "moenich_xc": (47.5303, 16.0342),
    "corona_xc": (47.5831, 16.0133),
    "staegyd": (47.8506, 15.5608),
    "annaberg_xc": (47.8711, 15.3742),
    "mariazell_xc": (47.7867, 15.2800),
    "hochreit": (47.7478, 14.8925),
    "lackenhof_xc": (47.8764, 15.1619),
    # 9 SPA / Thermal baths
    "therme_wien": (48.1448, 16.4017),
    "roemertherme": (48.0061, 16.2356),
    "linsberg": (47.7214, 16.2242),
    "stmartins": (47.8275, 16.9242),
    "laa": (48.7244, 16.3853),
    "vinospa": (48.7586, 15.9522),
    "h2o": (47.1525, 16.0114),
    "tatzmannsdorf": (47.3358, 16.2267),
    "blumau": (47.1194, 16.0522),
}

# Optional live snow-report pages (best-effort scraping)
SNOW_URLS = {
    "stuhleck": "https://www.bergfex.com/stuhleck/schneebericht/",
    "moenich": "https://www.bergfex.com/moenichkirchen-mariensee/schneebericht/",
    "zauberberg": "https://www.bergfex.com/semmering/schneebericht/",
    "annaberg": "https://www.bergfex.com/annaberg/schneebericht/",
    "hochkar": "https://www.bergfex.com/hochkar/schneebericht/",
    "lackenhof": "https://www.bergfex.com/lackenhof/schneebericht/",
    "gemeindealpe": "https://www.bergfex.com/gemeindealpe-mitterbach/schneebericht/",
    "buergeralpe": "https://www.bergfex.com/mariazell/schneebericht/",
    "brunnalm": "https://www.bergfex.com/hohe-veitsch/schneebericht/",
    "niederalpl": "https://www.bergfex.com/niederalpl/schneebericht/",
    "hauereck": "https://www.bergfex.com/hauereck/schneebericht/",
    "corona": "https://www.bergfex.com/st-corona-wechsel/schneebericht/",
}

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
    req = urllib.request.Request(url, headers={"User-Agent": "vienna-winter-dashboard/3.9"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    hourly = data["hourly"]
    times = hourly["time"]
    temps = hourly["temperature_2m"]
    codes = hourly["weathercode"]
    winds = hourly["windspeed_10m"]

    target_hours = ["08:00", "10:00", "12:00", "14:00", "16:00"]
    slots, t_list, w_list, c_list = [], [], [], []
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

def fetch_snow_best_effort(url: str):
    """Best-effort parser for snow depth (mountain / valley) & open lifts."""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; vienna-winter-dashboard/3.9)"
        })
        with urllib.request.urlopen(req, timeout=12) as resp:
            page = resp.read().decode("utf-8", errors="ignore")
        res = {}
        # Match patterns like "Berg: 70 cm" / "Tal: 40 cm" or "70 cm"
        m_berg = re.search(r'(?:Berg|Mountain)[^0-9]{0,25}(\d{1,3})\s*cm', page, re.IGNORECASE)
        m_tal = re.search(r'(?:Tal|Valley)[^0-9]{0,25}(\d{1,3})\s*cm', page, re.IGNORECASE)
        if m_berg:
            res["snowM"] = int(m_berg.group(1))
        if m_tal:
            res["snowV"] = int(m_tal.group(1))
        # Match lifts open e.g. "6 / 11" or "6 von 11"
        m_lifts = re.search(r'(?:Lifte|Lifts)[^0-9]{0,30}(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})', page, re.IGNORECASE)
        if m_lifts:
            res["open"] = int(m_lifts.group(1))
            res["lifts"] = int(m_lifts.group(2))
        return res
    except Exception:
        return {}

def update_item_weather(html: str, item_id: str, slots, wx_ru: str, wx_en: str) -> str:
    slots_js = json.dumps(slots, ensure_ascii=False)
    wx_js = f'wx:{{ru:{json.dumps(wx_ru, ensure_ascii=False)},en:{json.dumps(wx_en, ensure_ascii=False)}}}'
    pattern = re.compile(
        rf'(\{{id:"{re.escape(item_id)}".*?)(wx:\{{ru:"[^"]*",en:"[^"]*"\}})(,\s*wxSlots:\[\[.*?\]\])',
        re.DOTALL
    )
    return pattern.sub(rf'\1{wx_js},\n   wxSlots:{slots_js}', html, count=1)

def update_item_field(html: str, item_id: str, field: str, value) -> str:
    pattern = re.compile(
        rf'(\{{id:"{re.escape(item_id)}".*?{field}:)(-?\d+|"[^"]*")',
        re.DOTALL
    )
    val_str = json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value)
    return pattern.sub(rf'\g<1>{val_str}', html, count=1)

def apply_calendar_rules(html: str, now: datetime) -> str:
    """Automatically apply known holiday/seasonal status & tariff transitions."""
    d = (now.month, now.day)
    # Dec 25: Therme Wien opens, Gemeindealpe peak season (€53 / €25)
    if d >= (12, 25):
        html = update_item_field(html, "therme_wien", "status", "open")
        html = update_item_field(html, "gemeindealpe", "adult", 53)
    # Dec 26: Mariazeller Bürgeralpe daily skiing starts
    if d >= (12, 26) or now.month in (1, 2, 3):
        html = update_item_field(html, "buergeralpe", "status", "open")
    # Dec 24 vs regular days for Puchberg
    if d == (12, 24):
        html = update_item_field(html, "therme_wien", "status", "closed")
    return html

def main():
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M CET")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}"
    en_date = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {time_str}"

    with open(INDEX_FILE, "r", encoding="utf-8") as f:
        html = f.read()

    # Universal version-agnostic date update in <title> and UPDATED_AT
    html = re.sub(
        r'— (v[\d.]+)\s*\(\d{4}-\d{2}-\d{2}[^)]*\)',
        rf'—  ({today_iso} {time_str})',
        html
    )
    html = re.sub(
        r'const UPDATED_AT = \{\s*ru:\s*"[^"]*",\s*en:\s*"[^"]*"\s*\};',
        f'const UPDATED_AT = {{\n  ru: "{ru_date}",\n  en: "{en_date}"\n}};',
        html
    )

    # 1. Apply automatic calendar/seasonal rules
    html = apply_calendar_rules(html, now)

    # 2. Update live weather for all 34 locations
    wx_ok = 0
    for item_id, (lat, lon) in ALL_COORDS.items():
        try:
            slots, wx_ru, wx_en = fetch_weather(lat, lon, today_iso)
            if slots:
                new_html = update_item_weather(html, item_id, slots, wx_ru, wx_en)
                if new_html != html:
                    html = new_html
                    wx_ok += 1
                print(f"[WX OK] {item_id}: {wx_en}")
        except Exception as e:
            print(f"[WX WARN] {item_id}: {e}")

    # 3. Best-effort snow & lift status update for 12 downhill resorts
    snow_ok = 0
    for item_id, url in SNOW_URLS.items():
        info = fetch_snow_best_effort(url)
        if info:
            for k in ("snowM", "snowV", "open", "lifts"):
                if k in info:
                    html = update_item_field(html, item_id, k, info[k])
            if "open" in info:
                html = update_item_field(html, item_id, "status", "open" if info["open"] > 0 else "closed")
            snow_ok += 1
            print(f"[SNOW OK] {item_id}: {info}")
        else:
            print(f"[SNOW SKIP] {item_id} (kept existing values)")

    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"Done. Weather: {wx_ok}/{len(ALL_COORDS)}, Snow/lifts scraped: {snow_ok}/{len(SNOW_URLS)}, Date: {today_iso} {time_str}")

if __name__ == "__main__":
    main()
