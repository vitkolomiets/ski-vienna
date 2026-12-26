#!/usr/bin/env python3
"""
Data-driven daily updater for Vienna Winter Dashboard (v4.3).
Reads and writes ONLY data.json (clean separation of data from index.html).

Updates automatically on every run:
  1. meta.updatedAt (RU/EN) & meta.updatedIso (Europe/Vienna).
  2. Live daytime (08:00-16:00) weather from Open-Meteo for ALL 34 locations.
  3. Downhill resorts (dl): snowM, snowV, open, lifts, status from bergfex.com
     using BeautifulSoup4 (with regex fallback).
  4. Cross-Country trails (xc): openKm from bergfex.com (/langlaufen/).
  5. Calendar & text rules: builds fresh chgText WITH (DD.MM) prefix, ensures
     open lift counts are never stuck at 0 when a resort opens by schedule
     (e.g. Mariazeller Bürgeralpe from Dec 26), and rebuilds note from live
     stats + baseNote so stale dates never persist.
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

DATA_FILE = "data.json"
TZ = ZoneInfo("Europe/Vienna")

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
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-AT,de;q=0.9,en;q=0.8",
}


def fetch_html(url: str, timeout: int = 15, retries: int = 2) -> str:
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
    req = urllib.request.Request(url, headers={"User-Agent": "vienna-winter-dashboard/4.1"})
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
            t, w, c = round(temps[idx]), round(winds[idx]), int(codes[idx])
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
    res = {}
    if HAS_BS4:
        soup = BeautifulSoup(page, "html.parser")
        for dt in soup.find_all("dt"):
            label = dt.get_text(" ", strip=True).lower()
            dd = dt.find_next_sibling("dd")
            if not dd:
                continue
            val = dd.get_text(" ", strip=True)
            if "berg" in label or "mountain" in label:
                m = re.search(r"(\d{1,3})\s*cm", val, re.IGNORECASE)
                if m:
                    res["snowM"] = int(m.group(1))
            elif "tal" in label or "valley" in label:
                m = re.search(r"(\d{1,3})\s*cm", val, re.IGNORECASE)
                if m:
                    res["snowV"] = int(m.group(1))
            elif "lift" in label or "anlage" in label:
                m = re.search(r"(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})", val, re.IGNORECASE)
                if m:
                    res["open"] = int(m.group(1))
                    res["lifts"] = int(m.group(2))
        text = soup.get_text(" ", strip=True)
    else:
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))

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
    if HAS_BS4:
        text = BeautifulSoup(page, "html.parser").get_text(" ", strip=True)
    else:
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    m = re.search(r"(?:Loipen|Gesamt|Total|Trails)[^0-9]{0,30}(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if not m:
        m = re.search(r"(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if m:
        return {"openKm": int(round(float(m.group(1).replace(",", "."))))}
    return {}


def apply_rules(data: dict, now: datetime, parsed_dl_ids: set):
    d = (now.month, now.day)
    tag = f"({now.day:02d}.{now.month:02d}) "

    # Downhill rules
    for r in data["dl"]:
        rid = r["id"]
        if d == (12, 24) and rid in ("stuhleck", "moenich", "annaberg", "lackenhof", "hochkar"):
            r["chg"] = "bad"
            r["chgText"] = {"ru": f"{tag}Сокращённый день до 14:00", "en": f"{tag}Holiday hours until 14:00"}
        elif d >= (12, 25):
            r["chg"] = ""
            if rid == "stuhleck":
                r["chgText"] = {"ru": f"{tag}Обычный режим: 08:30–16:00", "en": f"{tag}Regular hours: 08:30–16:00"}
            elif rid in ("annaberg", "moenich"):
                r["chgText"] = {"ru": f"{tag}Обычный режим: 09:00–16:00", "en": f"{tag}Regular hours: 09:00–16:00"}
            elif rid == "gemeindealpe":
                r["adult"] = 53
                r["chgText"] = {"ru": f"{tag}Пиковый сезон (Hauptsaison): €53 взр. / €25 реб.", "en": f"{tag}Peak season (Hauptsaison): €53 adult / €25 child"}
            elif rid == "lackenhof":
                r["child"] = 22
                r["chg"] = "ok"
                r["chgText"] = {"ru": f"{tag}Обычный режим: 09:00–16:00 (€38/€22)", "en": f"{tag}Regular hours: 09:00–16:00 (€38/€22)"}
            elif rid == "hochkar":
                r["child"] = 24
                r["chg"] = "ok"
                r["chgText"] = {"ru": f"{tag}Обычный режим: 09:00–16:00 (€42/€24)", "en": f"{tag}Regular hours: 09:00–16:00 (€42/€24)"}
            elif rid == "buergeralpe":
                if d >= (12, 26) or now.month in (1, 2, 3):
                    r["status"] = "open"
                    r["chg"] = "ok"
                    # Fallback: if bergfex did not return a live open count (or returned 0 while opening today)
                    if r.get("open", 0) == 0 and (rid not in parsed_dl_ids or d == (12, 26)):
                        r["open"] = r.get("lifts", 4)
                    r["chgText"] = {"ru": f"{tag}Открыт ежедневно (зима 2026/27)", "en": f"{tag}Open daily (winter 2026/27)"}
                else:
                    r["chgText"] = {"ru": f"{tag}Ежедневное катание стартует 26 дек", "en": f"{tag}Daily skiing starts Dec 26"}

        # General safeguard: if a resort is explicitly marked open and parser skipped it, avoid showing 0/N
        if r.get("status") == "open" and r.get("open", 0) == 0 and rid not in parsed_dl_ids:
            r["open"] = r.get("lifts", 0)

        # Always rebuild note from live stats + baseNote (never keeps stale dates)
        if "baseNote" in r:
            r["note"] = {
                "ru": f"{r['open']}/{r['lifts']} подъёмников, снег {r['snowM']}/{r['snowV']} см. {r['baseNote']['ru']}",
                "en": f"{r['open']}/{r['lifts']} lifts, snow {r['snowM']}/{r['snowV']} cm. {r['baseNote']['en']}"
            }

    # SPA rules
    for r in data["spa"]:
        rid = r["id"]
        if rid == "therme_wien":
            if d == (12, 24):
                r["status"], r["chg"] = "closed", "bad"
                r["chgText"] = {"ru": f"{tag}ЗАКРЫТ (31.12: 09:00–14:00)", "en": f"{tag}CLOSED (Dec 31: 09:00–14:00)"}
            elif d in ((12, 25), (12, 26)):
                r["status"], r["chg"] = "open", "ok"
                r["chgText"] = {"ru": f"{tag}Открыт в праздничном режиме", "en": f"{tag}Open for holiday hours"}
            elif d == (12, 31):
                r["status"], r["chg"] = "open", ""
                r["chgText"] = {"ru": f"{tag}09:00–14:00 (последний вход 11:00)", "en": f"{tag}09:00–14:00 (last entry 11:00)"}
            else:
                r["status"], r["chg"] = "open", ""
                r["chgText"] = {"ru": f"{tag}Обычный режим", "en": f"{tag}Regular hours"}
        elif rid == "roemertherme":
            if d == (12, 24):
                r["chgText"] = {"ru": f"{tag}09:00–16:00 · 25–26.12: 10:00–22:00", "en": f"{tag}09:00–16:00 · Dec 25–26: 10:00–22:00"}
            elif d in ((12, 25), (12, 26)):
                r["chgText"] = {"ru": f"{tag}Праздничный режим: 10:00–22:00", "en": f"{tag}Holiday hours: 10:00–22:00"}
            elif d == (12, 31):
                r["chgText"] = {"ru": f"{tag}09:00–18:00", "en": f"{tag}09:00–18:00"}
            elif d == (1, 1):
                r["chgText"] = {"ru": f"{tag}14:00–22:00", "en": f"{tag}14:00–22:00"}
            else:
                r["chgText"] = {"ru": f"{tag}Обычный режим", "en": f"{tag}Regular hours"}


def main():
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M CET")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}"
    en_date = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {time_str}"

    print(f"Parser mode: {'BeautifulSoup4 + regex fallback' if HAS_BS4 else 'regex fallback only'}")

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    data["meta"]["updatedIso"] = f"{today_iso} {time_str}"
    data["meta"]["updatedAt"] = {"ru": ru_date, "en": en_date}

    # 1. Live weather for all 34 locations
    wx_ok = 0
    for section in ("dl", "xc", "spa"):
        for r in data[section]:
            try:
                slots, wx_ru, wx_en = fetch_weather(r["lat"], r["lon"], today_iso)
                if slots:
                    r["wxSlots"] = slots
                    r["wx"] = {"ru": wx_ru, "en": wx_en}
                    wx_ok += 1
                    print(f"[WX OK] {r['id']}: {wx_en}")
            except Exception as e:
                print(f"[WX WARN] {r['id']}: {e}")

    # 2. Fetch shared bergfex pages once
    page_cache = {}
    def get_page(url: str) -> str:
        if url not in page_cache:
            page_cache[url] = fetch_html(url)
            time.sleep(0.6)
        return page_cache[url]

    # 3. Downhill snow & lifts
    dl_ok = 0
    parsed_dl_ids = set()
    for r in data["dl"]:
        url = SNOW_URLS_DL.get(r["id"])
        if not url:
            continue
        try:
            info = parse_snow_dl(get_page(url))
            if info:
                for k in ("snowM", "snowV", "open", "lifts"):
                    if k in info:
                        r[k] = info[k]
                if "open" in info:
                    r["status"] = "open" if info["open"] > 0 else "closed"
                    parsed_dl_ids.add(r["id"])
                dl_ok += 1
                print(f"[DL SNOW OK] {r['id']}: {info}")
            else:
                print(f"[DL SNOW SKIP] {r['id']}")
        except Exception as e:
            print(f"[DL SNOW WARN] {r['id']}: {e}")

    # 4. Cross-country open km
    xc_ok = 0
    for r in data["xc"]:
        url = SNOW_URLS_XC.get(r["id"])
        if not url:
            continue
        try:
            info = parse_km_xc(get_page(url))
            if info and "openKm" in info:
                r["openKm"] = info["openKm"]
                r["kmKnown"] = True
                xc_ok += 1
                print(f"[XC KM OK] {r['id']}: {info}")
            else:
                print(f"[XC KM SKIP] {r['id']}")
        except Exception as e:
            print(f"[XC KM WARN] {r['id']}: {e}")

    # 5. Apply calendar/text rules & rebuild notes (with open-lifts fallback)
    apply_rules(data, now, parsed_dl_ids)

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Done. Date: {today_iso} {time_str} | Weather: {wx_ok}/34 | DL snow/lifts: {dl_ok}/13 | XC open km: {xc_ok}/10")


if __name__ == "__main__":
    main()
