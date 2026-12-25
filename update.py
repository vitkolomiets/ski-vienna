#!/usr/bin/env python3
"""
Maximum-coverage autonomous daily updater for Vienna Winter Dashboard (index.html v3.9+).

Uses BeautifulSoup4 (if installed, with graceful regex fallback) to extract:
  1. Header & footer date/time (<title>, UPDATED_AT, footer) — version-agnostic (any v3.x).
  2. Live daytime (08:00-16:00) weather from Open-Meteo for ALL 34 locations:
       - 13 Downhill resorts (DATA_DL)
       - 12 Cross-Country trails (DATA_XC)
       -  9 SPA / Thermal baths (DATA_SPA)
  3. Downhill resorts (DATA_DL):
       - snowM (mountain cm), snowV (valley cm), open lifts, total lifts, status
       - Multi-strategy extraction from bergfex.com (CSS/label/table/text via BeautifulSoup)
       - Automatic seasonal/holiday status, prices & bilingual chgText rules WITH (DD.MM) date prefix.
  4. Cross-Country trails (DATA_XC):
       - openKm & status from bergfex.com (/langlaufen/) using BeautifulSoup
  5. SPA / Thermal baths (DATA_SPA):
       - Automatic holiday schedules, open/closed status, chg & chgText rules WITH (DD.MM) date prefix.
"""

import json
import re
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

try:
    from bs4 import BeautifulSoup
    HAS_BS4 = True
except ImportError:
    HAS_BS4 = False

INDEX_FILE = "index.html"
TZ = ZoneInfo("Europe/Vienna")

# Coordinates (lat, lon) for ALL 34 locations
ALL_COORDS = {
    # 13 Downhill resorts (DATA_DL)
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
    # 12 Cross-Country trails (DATA_XC)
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
    # 9 SPA / Thermal baths (DATA_SPA)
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

# Live snow-report pages for all 13 Downhill resorts (including Puchberg)
SNOW_URLS_DL = {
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
    "puchberg": "https://www.bergfex.com/puchberg-schneeberg/schneebericht/",
}

# Live trail-status pages for Cross-Country (DATA_XC)
SNOW_URLS_XC = {
    "wechsel": "https://www.bergfex.com/wechsel-semmering/langlaufen/",
    "feistritz": "https://www.bergfex.com/wechsel-semmering/langlaufen/",
    "moenich_xc": "https://www.bergfex.com/wechsel-semmering/langlaufen/",
    "corona_xc": "https://www.bergfex.com/wechsel-semmering/langlaufen/",
    "staegyd": "https://www.bergfex.com/st-aegyd/langlaufen/",
    "annaberg_xc": "https://www.bergfex.com/annaberg/langlaufen/",
    "mariazell_xc": "https://www.bergfex.com/mariazell/langlaufen/",
    "hochreit": "https://www.bergfex.com/goestling-hochkar/langlaufen/",
    "lackenhof_xc": "https://www.bergfex.com/lackenhof/langlaufen/",
    "puchberg_xc": "https://www.bergfex.com/puchberg-schneeberg/langlaufen/",
}

RU_WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
RU_MONTHS = ["", "января", "февраля", "марта", "апреля", "мая", "июня",
             "июля", "августа", "сентября", "октября", "ноября", "декабря"]

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-AT,de;q=0.9,en;q=0.8",
}


def fetch_html(url: str, timeout: int = 15, retries: int = 2) -> str:
    """Fetch a webpage with browser-like headers and simple retry."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=BROWSER_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(1.5)
    raise last_err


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
    times, temps, codes, winds = hourly["time"], hourly["temperature_2m"], hourly["weathercode"], hourly["windspeed_10m"]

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


def parse_snow_dl(page: str) -> dict:
    """
    Extract snowM, snowV, open, lifts from a bergfex snow-report page.
    Uses BeautifulSoup structural parsing first, then regex fallback.
    """
    res = {}

    if HAS_BS4:
        soup = BeautifulSoup(page, "html.parser")
        for dt in soup.find_all("dt"):
            label = dt.get_text(" ", strip=True).lower()
            dd = dt.find_next_sibling("dd")
            if not dd:
                continue
            val_text = dd.get_text(" ", strip=True)
            if "berg" in label or "mountain" in label:
                m = re.search(r"(\d{1,3})\s*cm", val_text, re.IGNORECASE)
                if m:
                    res["snowM"] = int(m.group(1))
            elif "tal" in label or "valley" in label:
                m = re.search(r"(\d{1,3})\s*cm", val_text, re.IGNORECASE)
                if m:
                    res["snowV"] = int(m.group(1))
            elif "lift" in label or "anlage" in label:
                m = re.search(r"(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})", val_text, re.IGNORECASE)
                if m:
                    res["open"] = int(m.group(1))
                    res["lifts"] = int(m.group(2))
        text = soup.get_text(" ", strip=True)
    else:
        text = re.sub(r"<[^>]+>", " ", page)
        text = re.sub(r"\s+", " ", text)

    if "snowM" not in res:
        m = re.search(r"(?:Berg|Mountain)[^0-9]{0,25}(\d{1,3})\s*cm", text, re.IGNORECASE)
        if m:
            res["snowM"] = int(m.group(1))
    if "snowV" not in res:
        m = re.search(r"(?:Tal|Valley)[^0-9]{0,25}(\d{1,3})\s*cm", text, re.IGNORECASE)
        if m:
            res["snowV"] = int(m.group(1))
    if "open" not in res:
        m = re.search(r"(?:Offene\s+Lifte|Lifte|Lifts)[^0-9]{0,30}(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})", text, re.IGNORECASE)
        if m:
            res["open"] = int(m.group(1))
            res["lifts"] = int(m.group(2))

    return res


def parse_km_xc(page: str) -> dict:
    """Extract openKm from a bergfex cross-country page."""
    if HAS_BS4:
        soup = BeautifulSoup(page, "html.parser")
        text = soup.get_text(" ", strip=True)
    else:
        text = re.sub(r"<[^>]+>", " ", page)
        text = re.sub(r"\s+", " ", text)

    m = re.search(r"(?:Loipen|Gesamt|Total|Trails)[^0-9]{0,30}(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if not m:
        m = re.search(r"(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if m:
        return {"openKm": int(round(float(m.group(1).replace(",", "."))))}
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
        rf'(\{{id:"{re.escape(item_id)}".*?\b{field}:)(-?\d+(?:\.\d+)?|"[^"]*")',
        re.DOTALL
    )
    val_str = json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value)
    return pattern.sub(rf'\g<1>{val_str}', html, count=1)


def update_item_bilingual(html: str, item_id: str, field: str, ru_text: str, en_text: str) -> str:
    js_obj = f'{{ru:{json.dumps(ru_text, ensure_ascii=False)},en:{json.dumps(en_text, ensure_ascii=False)}}}'
    pattern = re.compile(
        rf'(\{{id:"{re.escape(item_id)}".*?\b{field}:)\{{ru:"[^"]*",en:"[^"]*"\}}',
        re.DOTALL
    )
    return pattern.sub(rf'\g<1>{js_obj}', html, count=1)


def apply_calendar_and_text_rules(html: str, now: datetime) -> str:
    """Automatically update holiday/seasonal statuses, prices AND chgText WITH (DD.MM) date prefix."""
    d = (now.month, now.day)
    tag = f"({now.day:02d}.{now.month:02d}) "

    # --- DOWNHILL (DATA_DL) ---
    if d == (12, 24):
        for rid in ("stuhleck", "moenich", "annaberg", "lackenhof", "hochkar"):
            html = update_item_field(html, rid, "chg", "bad")
            html = update_item_bilingual(
                html, rid, "chgText",
                f"{tag}Сокращённый день до 14:00",
                f"{tag}Holiday hours until 14:00"
            )
    elif d >= (12, 25):
        html = update_item_field(html, "stuhleck", "chg", "")
        html = update_item_bilingual(html, "stuhleck", "chgText", f"{tag}Обычный режим: 08:30–16:00", f"{tag}Regular hours: 08:30–16:00")
        html = update_item_field(html, "annaberg", "chg", "")
        html = update_item_bilingual(html, "annaberg", "chgText", f"{tag}Обычный режим: 09:00–16:00", f"{tag}Regular hours: 09:00–16:00")
        html = update_item_field(html, "moenich", "chg", "")
        html = update_item_bilingual(html, "moenich", "chgText", f"{tag}Обычный режим: 09:00–16:00", f"{tag}Regular hours: 09:00–16:00")
        html = update_item_field(html, "gemeindealpe", "adult", 53)
        html = update_item_field(html, "gemeindealpe", "chg", "")
        html = update_item_bilingual(
            html, "gemeindealpe", "chgText",
            f"{tag}Пиковый сезон (Hauptsaison): €53 взр. / €25 реб.",
            f"{tag}Peak season (Hauptsaison): €53 adult / €25 child"
        )
        html = update_item_field(html, "lackenhof", "child", 22)
        html = update_item_field(html, "lackenhof", "chg", "ok")
        html = update_item_bilingual(html, "lackenhof", "chgText", f"{tag}Обычный режим: 09:00–16:00 (€38/€22)", f"{tag}Regular hours: 09:00–16:00 (€38/€22)")
        html = update_item_field(html, "hochkar", "child", 24)
        html = update_item_field(html, "hochkar", "chg", "ok")
        html = update_item_bilingual(html, "hochkar", "chgText", f"{tag}Обычный режим: 09:00–16:00 (€42/€24)", f"{tag}Regular hours: 09:00–16:00 (€42/€24)")

    if d >= (12, 26) or now.month in (1, 2, 3):
        html = update_item_field(html, "buergeralpe", "status", "open")
        html = update_item_field(html, "buergeralpe", "chg", "ok")
        html = update_item_bilingual(html, "buergeralpe", "chgText", f"{tag}Открыт ежедневно (зима 2026/27)", f"{tag}Open daily (winter 2026/27)")
    else:
        html = update_item_bilingual(html, "buergeralpe", "chgText", f"{tag}Ежедневное катание стартует 26 дек", f"{tag}Daily skiing starts Dec 26")

    # --- SPA / THERMAL (DATA_SPA) ---
    if d == (12, 24):
        html = update_item_field(html, "therme_wien", "status", "closed")
        html = update_item_field(html, "therme_wien", "chg", "bad")
        html = update_item_bilingual(html, "therme_wien", "chgText", f"{tag}ЗАКРЫТ (31.12: 09:00–14:00)", f"{tag}CLOSED (Dec 31: 09:00–14:00)")
        html = update_item_bilingual(html, "roemertherme", "chgText", f"{tag}09:00–16:00 · 25–26.12: 10:00–22:00", f"{tag}09:00–16:00 · Dec 25–26: 10:00–22:00")
    elif d in ((12, 25), (12, 26)):
        html = update_item_field(html, "therme_wien", "status", "open")
        html = update_item_field(html, "therme_wien", "chg", "ok")
        html = update_item_bilingual(html, "therme_wien", "chgText", f"{tag}Открыт в праздничном режиме", f"{tag}Open for holiday hours")
        html = update_item_bilingual(html, "roemertherme", "chgText", f"{tag}Праздничный режим: 10:00–22:00", f"{tag}Holiday hours: 10:00–22:00")
    elif d == (12, 31):
        html = update_item_field(html, "therme_wien", "status", "open")
        html = update_item_field(html, "therme_wien", "chg", "")
        html = update_item_bilingual(html, "therme_wien", "chgText", f"{tag}09:00–14:00 (последний вход 11:00)", f"{tag}09:00–14:00 (last entry 11:00)")
        html = update_item_bilingual(html, "roemertherme", "chgText", f"{tag}09:00–18:00", f"{tag}09:00–18:00")
    elif d == (1, 1):
        html = update_item_field(html, "therme_wien", "status", "open")
        html = update_item_field(html, "therme_wien", "chg", "")
        html = update_item_bilingual(html, "roemertherme", "chgText", f"{tag}14:00–22:00", f"{tag}14:00–22:00")
        html = update_item_bilingual(html, "therme_wien", "chgText", f"{tag}Обычный режим (проверяйте онлайн)", f"{tag}Regular hours (check online)")
    else:
        html = update_item_field(html, "therme_wien", "status", "open")
        html = update_item_field(html, "therme_wien", "chg", "")
        html = update_item_bilingual(html, "therme_wien", "chgText", f"{tag}Обычный режим", f"{tag}Regular hours")
        html = update_item_bilingual(html, "roemertherme", "chgText", f"{tag}Обычный режим", f"{tag}Regular hours")

    return html


def main():
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M CET")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}"
    en_date = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {time_str}"

    print(f"Parser mode: {'BeautifulSoup4 + regex fallback' if HAS_BS4 else 'regex fallback only (pip install beautifulsoup4 recommended)'}")

    with open(INDEX_FILE, "r", encoding="utf-8") as f:
        html = f.read()

    # 1. Universal version-agnostic header & footer date/time update
    html = re.sub(
        r'— (v[\d.]+)\s*\(\d{4}-\d{2}-\d{2}[^)]*\)',
        rf'— \1 ({today_iso} {time_str})',
        html
    )
    html = re.sub(
        r'const UPDATED_AT = \{\s*ru:\s*"[^"]*",\s*en:\s*"[^"]*"\s*\};',
        f'const UPDATED_AT = {{\n  ru: "{ru_date}",\n  en: "{en_date}"\n}};',
        html
    )
    html = re.sub(
        r'Данные на \d+ [а-яё]+ \d{4}, \d{2}:\d{2} CET',
        f'Данные на {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}',
        html
    )
    html = re.sub(
        r'Data for [A-Za-z]+ \d+, \d{4}, \d{2}:\d{2} CET',
        f'Data for {now.strftime("%B")} {now.day}, {now.year}, {time_str}',
        html
    )

    # 2. Automatic calendar, tariff & text rules WITH (DD.MM) date prefix across Downhill + SPA
    html = apply_calendar_and_text_rules(html, now)

    # 3. Live weather for ALL 34 locations (DL + XC + SPA)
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

    # 4. Cache fetched pages so shared URLs (e.g. wechsel-semmering) are downloaded only once
    page_cache = {}

    def get_page(url: str) -> str:
        if url not in page_cache:
            page_cache[url] = fetch_html(url)
            time.sleep(0.6)
        return page_cache[url]

    # 5. Downhill snow depth & lift status (all 13 resorts)
    dl_ok = 0
    for item_id, url in SNOW_URLS_DL.items():
        try:
            info = parse_snow_dl(get_page(url))
            if info:
                for k in ("snowM", "snowV", "open", "lifts"):
                    if k in info:
                        html = update_item_field(html, item_id, k, info[k])
                if "open" in info:
                    html = update_item_field(html, item_id, "status", "open" if info["open"] > 0 else "closed")
                dl_ok += 1
                print(f"[DL SNOW OK] {item_id}: {info}")
            else:
                print(f"[DL SNOW SKIP] {item_id} (no match in page)")
        except Exception as e:
            print(f"[DL SNOW WARN] {item_id}: {e}")

    # 6. Cross-Country open km (10 trails sharing regional pages)
    xc_ok = 0
    for item_id, url in SNOW_URLS_XC.items():
        try:
            info = parse_km_xc(get_page(url))
            if info and "openKm" in info:
                html = update_item_field(html, item_id, "openKm", info["openKm"])
                xc_ok += 1
                print(f"[XC KM OK] {item_id}: {info}")
            else:
                print(f"[XC KM SKIP] {item_id} (no match in page)")
        except Exception as e:
            print(f"[XC KM WARN] {item_id}: {e}")

    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        f.write(html)

    print(
        f"Done. Date: {today_iso} {time_str} | "
        f"Weather: {wx_ok}/{len(ALL_COORDS)} | "
        f"DL snow/lifts: {dl_ok}/{len(SNOW_URLS_DL)} | "
        f"XC open km: {xc_ok}/{len(SNOW_URLS_XC)}"
    )


if __name__ == "__main__":
    main()
