#!/usr/bin/env python3
"""
Fast & reliable daily updater for Vienna Winter & Cinema Dashboard (v5.34).
- 3-source tiered fetching with freshest-date selection:
  1) Official resort site (urllib -> Playwright fallback)
  2) bergfex.at (Playwright fallback)
  3) skiresort.at (urllib -> Playwright fallback)
- Parses publication/update dates (e.g. "Aktualisiert am: 29. Dez.", "29.12.2026")
  from each available source, picks the freshest valid report (or first available
  with data), and records source name + update date in r["snowSource"] and r["snowDate"].
- Updates Open-Meteo weather (34 locations), resorts, and Cinema (with >=2 overwrite guard).
"""

import json
import re
import time
import urllib.request
from datetime import datetime, date
from zoneinfo import ZoneInfo

try:
    from bs4 import BeautifulSoup
    HAS_BS4 = True
except ImportError:
    HAS_BS4 = False

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

DATA_FILE = "data.json"
TZ = ZoneInfo("Europe/Vienna")

OFFICIAL_URLS_DL = {
    "corona": "https://www.wexlarena.at/de/service-infos/service/wetterwebcam",
    "moenich": "https://www.erlebnisalm.com/liftstatus-schneehoehen",
    "stuhleck": "https://www.stuhleck.at/de/skiregion/aktuell/pisten-and-schneebericht",
    "zauberberg": "https://www.semmering.com/en/slopes-lifts/",
    "annaberg": "https://www.annaberg.info/schneebericht",
    "puchberg": "https://www.schneebergsesselbahn.at/berichte",
    "brunnalm": "https://www.brunnalm-hoheveitsch.at/",
    "hauereck": "https://content.bergfex.at/schneebericht/170/",
    "niederalpl": "https://www.niederalpl.at/",
    "gemeindealpe": "https://www.gemeindealpe.at/liftstatus-und-schneehoehen",
    "buergeralpe": "https://content.bergfex.at/lifte/28/",
    "lackenhof": "https://www.oetscher.at/wetter-webcams",
    "hochkar": "https://www.hochkar.com/liftstatus",
    "kirchbach": "https://www.bergfex.at/kirchbach/schneebericht/",
}

BERGFEX_FALLBACK_DL = {
    "corona": "https://www.bergfex.at/stcorona-wechsel/schneebericht/",
    "moenich": "https://www.bergfex.at/moenichkirchen-mariensee/schneebericht/",
    "stuhleck": "https://www.bergfex.at/semmering-stuhleck/schneebericht/",
    "zauberberg": "https://www.bergfex.at/semmering-hirschenkogel/schneebericht/",
    "annaberg": "https://www.bergfex.at/annaberg/schneebericht/",
    "puchberg": "https://www.bergfex.at/puchberg-schneeberg/schneebericht/",
    "brunnalm": "https://www.bergfex.at/veitsch-brunnalm/schneebericht/",
    "hauereck": "https://www.bergfex.at/hauereck/schneebericht/",
    "niederalpl": "https://www.bergfex.at/niederalpl/schneebericht/",
    "gemeindealpe": "https://www.bergfex.at/gemeindealpe/schneebericht/",
    "buergeralpe": "https://www.bergfex.at/mariazell-buergeralpe/schneebericht/",
    "lackenhof": "https://www.bergfex.at/oetscher-lackenhof/schneebericht/",
    "hochkar": "https://www.bergfex.at/hochkar/schneebericht/",
    "kirchbach": "https://www.bergfex.at/kirchbach/",
}

SKIRESORT_URLS_DL = {
    "corona": "https://www.skiresort.at/skigebiet/wexl-arena-st-corona-am-wechsel/schneebericht/",
    "moenich": "https://www.skiresort.at/skigebiet/moenichkirchen-mariensee/schneebericht/",
    "stuhleck": "https://www.skiresort.at/skigebiet/stuhleck-spital-am-semmering/schneebericht/",
    "zauberberg": "https://www.skiresort.at/skigebiet/zauberberg-semmering/schneebericht/",
    "annaberg": "https://www.skiresort.at/skigebiet/annaberg/schneebericht/",
    "puchberg": "https://www.skiresort.at/skigebiet/schneeberg/",
    "brunnalm": "https://www.skiresort.at/skigebiet/brunnalm-hohe-veitsch-veitsch-st-barbara-im-muerztal/",
    "hauereck": "https://www.skiresort.at/skigebiet/hauereck-st-kathrein-am-hauenstein/schneebericht/",
    "niederalpl": "https://www.skiresort.at/skigebiet/niederalpl-muerzsteg-neuberg-an-der-muerz/schneebericht/",
    "gemeindealpe": "https://www.skiresort.at/skigebiet/gemeindealpe-mitterbach-am-erlaufsee/schneebericht/",
    "buergeralpe": "https://www.skiresort.at/skigebiet/buergeralpe-mariazell/schneebericht/",
    "lackenhof": "https://www.skiresort.at/skigebiet/oetscher-lackenhof-gaming/schneebericht/",
    "hochkar": "https://www.skiresort.at/skigebiet/hochkar-goestling/schneebericht/",
    "kirchbach": "https://www.bergfex.at/kirchbach/",
}

OFFICIAL_URLS_XC = {
    "staegyd": "https://www.staegyd.at/langlaufen",
    "annaberg_xc": "https://www.annaberg.info/langlaufen",
    "mariazell_xc": "https://www.mariazellerland-blog.at/",
    "hochreit": "https://www.goestling-hochkar.at/langlaufen",
    "lackenhof_xc": "https://www.oetscher.at/langlaufen",
    "puchberg_xc": "https://www.puchberg.at/langlaufen",
}

RU_WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
RU_MONTHS = ["", "января", "февраля", "марта", "апреля", "мая", "июня",
             "июля", "августа", "сентября", "октября", "ноября", "декабря"]

DE_MONTHS = {
    "jan": 1, "janner": 1, "jänner": 1, "feb": 2, "mär": 3, "mar": 3, "maerz": 3,
    "apr": 4, "mai": 5, "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dez": 12, "dec": 12,
}

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-AT,de;q=0.9,en;q=0.8",
}

KIDS_KEYWORDS = (
    "kinder", "family", "familien", "animation", "zeichentrick",
    "neinhorn", "angry birds", "asterix", "kater mit hut", "paw patrol",
    "frozen", "minions", "moana", "vaiana", "disney", "pixar", "dreamworks",
    "home alone", "kevin - allein", "wildwood", "rafadan tayfa"
)


def classify_kids(title: str, age_str: str = "", raw_text: str = "") -> tuple[bool, str]:
    blob = f"{title} {age_str} {raw_text}".lower()
    m_age = re.search(r"(?:fsk|jmk|ab|jugendfreigabe)[^\d]{0,6}(\d{1,2})", blob)
    if m_age:
        age_num = int(m_age.group(1))
        return (age_num <= 6, f"{age_num}+")
    if any(k in blob for k in KIDS_KEYWORDS):
        return (True, "0+")
    return (False, age_str or "12+")


def html_to_text(page: str) -> str:
    if HAS_BS4:
        return BeautifulSoup(page, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))


def extract_update_date(text: str, now: datetime):
    """Extract publication/update date from report text. Returns (date_obj | None, display_str)."""
    # 1. "Aktualisiert am: 29. Dez." or "Aktualisiert am 29. Dez. 2026"
    m = re.search(
        r"(?:Aktualisiert(?:\s+am)?|Zuletzt\s+aktualisiert|Updated(?:\s+on)?|Stand|Schneebericht,?)[\s:]*?(\d{1,2})\.\s*([A-Za-zÄäÖöÜü]{3,9})\.?\s*(20\d{2})?",
        text, re.IGNORECASE
    )
    if m:
        day = int(m.group(1))
        mon_key = m.group(2).lower()[:3]
        mon = DE_MONTHS.get(mon_key)
        if mon and 1 <= day <= 31:
            yr = int(m.group(3)) if m.group(3) else now.year
            if not m.group(3) and mon > now.month + 1:
                yr -= 1
            try:
                d = date(yr, mon, day)
                return d, f"{day:02d}.{mon:02d}.{yr}"
            except ValueError:
                pass

    # 2. "Aktualisiert am: 29.12.2026" or "Stand: 29.12.2026"
    m2 = re.search(
        r"(?:Aktualisiert(?:\s+am)?|Zuletzt\s+aktualisiert|Updated(?:\s+on)?|Stand|Schneebericht,?)[\s:]*?(\d{1,2})\.(\d{1,2})\.(20\d{2})?",
        text, re.IGNORECASE
    )
    if m2:
        day, mon = int(m2.group(1)), int(m2.group(2))
        yr = int(m2.group(3)) if m2.group(3) else now.year
        if 1 <= mon <= 12 and 1 <= day <= 31:
            try:
                d = date(yr, mon, day)
                return d, f"{day:02d}.{mon:02d}.{yr}"
            except ValueError:
                pass

    return None, ""


def fetch_html_urllib(url: str, timeout: int = 10) -> str:
    req = urllib.request.Request(url, headers=BROWSER_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def dismiss_cookies(page):
    for label in ("Alle akzeptieren", "Akzeptieren", "Accept all", "Zustimmen", "Einverstanden", "OK"):
        try:
            btn = page.locator(f"button:has-text('{label}')").first
            if btn.is_visible(timeout=500):
                btn.click(timeout=800)
                page.wait_for_timeout(300)
                return
        except Exception:
            continue


def fetch_html_playwright(pw_browser, url: str, wait_ms: int = 1500, timeout_ms: int = 18000, wait_networkidle: bool = False) -> str:
    context = pw_browser.new_context(
        user_agent=BROWSER_HEADERS["User-Agent"],
        locale="de-AT",
        viewport={"width": 1280, "height": 900},
    )
    page = context.new_page()
    try:
        until = "networkidle" if wait_networkidle else "domcontentloaded"
        page.goto(url, wait_until=until, timeout=timeout_ms)
        page.wait_for_timeout(wait_ms)
        dismiss_cookies(page)
        page.wait_for_timeout(400)
        return page.content()
    finally:
        page.close()
        context.close()


def fetch_html_smart(url: str, pw_browser=None, use_pw_first: bool = False, wait_ms: int = 1500, wait_networkidle: bool = False) -> str:
    if use_pw_first and pw_browser:
        try:
            html = fetch_html_playwright(pw_browser, url, wait_ms=wait_ms, wait_networkidle=wait_networkidle)
            if html and len(html) > 500:
                return html
        except Exception:
            pass
    try:
        html = fetch_html_urllib(url)
        if html and len(html) > 500:
            return html
    except Exception:
        if pw_browser and not use_pw_first:
            return fetch_html_playwright(pw_browser, url, wait_ms=wait_ms, wait_networkidle=wait_networkidle)
        raise
    return ""


def wmo_to_icon_ru_en(code: int):
    if code == 0: return "☀️", "ясно", "clear"
    if code in (1, 2): return "⛅", "облачно", "partly cloudy"
    if code == 3: return "☁️", "пасмурно", "cloudy"
    if code in (45, 48): return "🌫️", "туман", "fog"
    if code in (71, 73, 75, 77, 85, 86): return "🌨️", "снег", "snow"
    if code in (51, 53, 55, 61, 63, 65, 80, 81, 82): return "🌧️", "дождь", "rain"
    return "☁️", "облачно", "cloudy"


def fetch_weather(lat: float, lon: float, today_iso: str):
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}&hourly=temperature_2m,weathercode,windspeed_10m"
        f"&timezone=Europe%2FVienna&start_date={today_iso}&end_date={today_iso}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "vienna-winter-dashboard/5.15"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    hourly = data["hourly"]
    times, temps, codes, winds = hourly["time"], hourly["temperature_2m"], hourly["weathercode"], hourly["windspeed_10m"]
    slots, t_list, w_list, c_list = [], [], [], []
    for hr in ("08:00", "10:00", "12:00", "14:00", "16:00"):
        key = f"{today_iso}T{hr}"
        if key in times:
            i = times.index(key)
            t, w, c = round(temps[i]), round(winds[i]), int(codes[i])
            ic, _, _ = wmo_to_icon_ru_en(c)
            slots.append([hr, ic, t, w])
            t_list.append(t); w_list.append(w); c_list.append(c)
    if not slots:
        return None, None, None
    main_code = max(set(c_list), key=c_list.count)
    ic, d_ru, d_en = wmo_to_icon_ru_en(main_code)
    return (
        slots,
        f"{ic} {min(t_list)}…{max(t_list)}°C · {d_ru}, ~{round(sum(w_list)/len(w_list))} км/ч",
        f"{ic} {min(t_list)}…{max(t_list)}°C · {d_en}, ~{round(sum(w_list)/len(w_list))} km/h",
    )


def parse_snow_dl(page: str) -> dict:
    res = {}
    text = html_to_text(page)
    # skiresort.at style: "50 cm Berg (1039 m)" / "40 cm Tal (865 m)"
    m = re.search(r"(\d{1,3})\s*cm\s*Berg\s*\(", text, re.IGNORECASE)
    if m:
        res["snowM"] = int(m.group(1))
    else:
        m = re.search(r"(?:Bergstation|Berg|Mountain|Gipfel|Schneehöhe\s*Berg)[^0-9]{0,60}?(\d{1,3})\s*cm", text, re.IGNORECASE)
        if m:
            res["snowM"] = int(m.group(1))

    m = re.search(r"(\d{1,3})\s*cm\s*Tal\s*\(", text, re.IGNORECASE)
    if m:
        res["snowV"] = int(m.group(1))
    else:
        m = re.search(r"(?:Talstation|Tal|Valley|Ort|Schneehöhe\s*Tal)[^0-9]{0,60}?(\d{1,3})\s*cm", text, re.IGNORECASE)
        if m:
            res["snowV"] = int(m.group(1))

    # skiresort.at style: "5 von 6 Lifte/Bahnen"
    m = re.search(r"(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})\s*(?:Lifte/Bahnen|Lifte|Anlagen|Lifts|geöffnet|offen)", text, re.IGNORECASE)
    if m:
        res["open"], res["lifts"] = int(m.group(1)), int(m.group(2))
    else:
        m2 = re.search(r"(?:Geöffnete\s+Anlagen|Offene\s+Lifte|Lifte\s+geöffnet|Lifte\s+offen|Anlagen\s+offen|Anlagen|Lifte|Lifts)[^0-9]{0,50}?(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})", text, re.IGNORECASE)
        if m2:
            res["open"], res["lifts"] = int(m2.group(1)), int(m2.group(2))

    if "snowM" not in res:
        all_cm = [int(x) for x in re.findall(r"\b(\d{1,3})\s*cm\b", text, re.IGNORECASE)]
        all_cm = [x for x in all_cm if 5 <= x <= 400]
        if all_cm:
            res["snowM"] = max(all_cm)
            if len(all_cm) >= 2 and "snowV" not in res:
                res["snowV"] = min(all_cm)
    if "lifts" in res and "open" in res:
        if res["open"] > res["lifts"]:
            res["open"] = res["lifts"]
        if res["open"] < 0:
            res["open"] = 0
    return res


def parse_km_xc(page: str) -> dict:
    text = html_to_text(page)
    m = re.search(r"(?:Loipen|Gesamt|Total|Trails|präpariert|offen)[^0-9]{0,50}?(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if m: return {"openKm": int(round(float(m.group(1).replace(",", "."))))}
    m2 = re.search(r"(\d{1,3}(?:[.,]\d)?)\s*km\s*(?:gespurt|präpariert|offen|geöffnet)", text, re.IGNORECASE)
    if m2: return {"openKm": int(round(float(m2.group(1).replace(",", "."))))}
    return {}


def parse_cineplexx_dom(html: str) -> list:
    if not HAS_BS4: return []
    soup = BeautifulSoup(html, "html.parser")
    movies, seen = [], set()
    cards = soup.select("article, [class*='movie'], [class*='Movie'], [class*='film'], [class*='Film'], [class*='program'], [class*='showtime'], [data-movie], section > div")
    for card in cards:
        h = card.find(["h2", "h3", "h4"])
        if not h: continue
        title = h.get_text(" ", strip=True)
        if not title or len(title) < 2 or len(title) > 90 or title.lower() in seen: continue
        if any(bad in title.lower() for bad in ("cookie", "newsletter", "filter", "suche", "search", "impressum", "datenschutz")): continue
        raw = card.get_text(" ", strip=True)
        times = sorted(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", raw)))
        if not times or len(times) > 15: continue
        seen.add(title.lower())
        kids, age = classify_kids(title, "", raw)
        showtimes = [{"time": t, "format": ("3D" if "3D" in raw else "2D") + (" OV" if "OV" in raw else (" OmU" if "OmU" in raw else "")), "hall": {"ru": "", "en": ""}} for t in times]
        movies.append({"title": title, "genres": ["animation", "family"] if kids else ["action"], "kids": kids, "age": age, "duration": "", "showtimes": showtimes})
    return movies


def update_diff_dl(r: dict, info: dict, now: datetime, src_label: str = "", pub_date: str = ""):
    tag = f"({now.day:02d}.{now.month:02d}) "
    meta_note = ""

    parts_ru, parts_en = [], []
    base = r.get("prevDay") or r
    old_o, old_m, old_v = base.get("open", r.get("open", 0)), base.get("snowM", r.get("snowM", 0)), base.get("snowV", r.get("snowV", 0))
    if "open" in info and info["open"] != old_o:
        d = info["open"] - old_o
        parts_ru.append(f"лифты: {old_o} → {info['open']} ({d:+d})")
        parts_en.append(f"lifts: {old_o} → {info['open']} ({d:+d})")
    if "snowM" in info and info["snowM"] != old_m:
        d = info["snowM"] - old_m
        parts_ru.append(f"снег гора: {old_m} → {info['snowM']} см ({d:+d})")
        parts_en.append(f"snow mtn: {old_m} → {info['snowM']} cm ({d:+d})")
    if "snowV" in info and info["snowV"] != old_v:
        d = info["snowV"] - old_v
        parts_ru.append(f"долина: {old_v} → {info['snowV']} см ({d:+d})")
        parts_en.append(f"valley: {old_v} → {info['snowV']} cm ({d:+d})")

    if parts_ru:
        d_open  = info.get("open", old_o)  - old_o
        d_snowM = info.get("snowM", old_m) - old_m
        d_snowV = info.get("snowV", old_v) - old_v
        score = d_open * 3 + d_snowM * 2 + d_snowV * 1

        if d_open > 0 or d_snowM > 0:
            # Keep green if lifts or mountain snow increased vs previous day
            r["chg"] = "ok"
        elif info.get("open", old_o) == 0 or d_open < 0 or d_snowM < 0:
            # Red if closed or lifts / mountain snow decreased
            r["chg"] = "bad"
        elif d_snowV < 0:
            r["chg"] = "warn"
        elif d_snowV > 0:
            r["chg"] = "ok"
        else:
            r["chg"] = "warn"

        r["chgText"] = {
            "ru": tag + "Со вчера: " + ", ".join(parts_ru) + meta_note,
            "en": tag + "Since yesterday: " + ", ".join(parts_en) + meta_note,
        }
    else:
        r["chg"] = ""
        o_val = info.get("open", old_o)
        l_val = info.get("lifts", r.get("lifts", 0))
        m_val = info.get("snowM", old_m)
        v_val = info.get("snowV", old_v)
        r["chgText"] = {
            "ru": f"{tag}Без изменений: {o_val}/{l_val} подъёмников, снег {m_val}/{v_val} см",
            "en": f"{tag}No change: {o_val}/{l_val} lifts, snow {m_val}/{v_val} cm",
        }


def main():
    t0 = time.time()
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M CET")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}"
    en_date = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {time_str}"

    print(f"Updater v5.34 | BS4={HAS_BS4} | Playwright={HAS_PLAYWRIGHT}")

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    data["meta"]["version"] = "v5.34"
    data["meta"]["updatedIso"] = f"{today_iso} {time_str}"
    data["meta"]["updatedAt"] = {"ru": ru_date, "en": en_date}

    # Snapshot previous-day baseline once per calendar day (first run of the day)
    # so subsequent intraday runs (08:17, 12:17, 16:17, 18:17, 23:17) compare against yesterday,
    # NOT against the previous intraday run.
    if data["meta"].get("baselineDate") != today_iso:
        for _r in data.get("dl", []):
            _r["prevDay"] = {
                "open": _r.get("open", 0),
                "lifts": _r.get("lifts", 0),
                "snowM": _r.get("snowM", 0),
                "snowV": _r.get("snowV", 0),
            }
        data["meta"]["baselineDate"] = today_iso


    # Strip any legacy trailing " [source, date]" or " [date]" from existing chgText entries
    for _sec in ("dl", "xc"):
        for _r in data.get(_sec, []):
            _ct = _r.get("chgText")
            if isinstance(_ct, dict):
                for _lang in ("ru", "en"):
                    if _lang in _ct and isinstance(_ct[_lang], str):
                        _ct[_lang] = re.sub(r"\s*\[[^\]]*\]\s*$", "", _ct[_lang])

    # Calendar rules for seasonal ice rinks
    today_d = now.date()
    for _r in data.get("ice", []):
        if _r.get("id") == "eistraum_xmas":
            if today_d == date(2026, 12, 31) or date(2027, 1, 7) <= today_d <= date(2027, 1, 21):
                _r["status"] = "closed"
            elif today_d >= date(2027, 1, 22):
                _r["status"] = "open"
                _r["name"] = "Wiener Eistraum 2027 (Sky Rink)"
                _r["hours"] = {
                    "ru": "22.01–7.03.2027: 10:00–22:00",
                    "en": "Jan 22–Mar 7, 2027: 10:00–22:00"
                }

    for section in ("dl", "xc", "spa", "ice"):
        for r in data.get(section, []):
            try:
                slots, w_ru, w_en = fetch_weather(r["lat"], r["lon"], today_iso)
                if slots: r["wxSlots"], r["wx"] = slots, {"ru": w_ru, "en": w_en}
            except Exception as e:
                print(f"[WX WARN] {r['id']}: {e}")

    pw_ctx = pw_browser = None
    if HAS_PLAYWRIGHT:
        try:
            pw_ctx = sync_playwright().start()
            pw_browser = pw_ctx.chromium.launch(headless=True)
        except Exception as e:
            print(f"[PW WARN] {e}")

    cache = {}
    def get_page(url, pw_first=False, wait_ms=1200):
        key = (url, pw_first)
        if key not in cache:
            cache[key] = fetch_html_smart(url, pw_browser=pw_browser, use_pw_first=pw_first, wait_ms=wait_ms, wait_networkidle=pw_first)
            time.sleep(0.15)
        return cache[key]

    try:
        for r in data.get("dl", []):
            rid = r["id"]
            candidates = []  # list of (priority, date_obj, date_str, src_name, info)

            # Step 1 & 2: fast urllib-first checks (official + skiresort.at)
            fast_sources = [
                (1, "official", OFFICIAL_URLS_DL.get(rid), False, 1200),
                (2, "skiresort.at", SKIRESORT_URLS_DL.get(rid), False, 1200),
            ]
            for prio, src_name, url, pw_first, wait_ms in fast_sources:
                if not url:
                    continue
                try:
                    page_html = get_page(url, pw_first=pw_first, wait_ms=wait_ms)
                    info = parse_snow_dl(page_html)
                    if info:
                        txt = html_to_text(page_html)
                        d_obj, d_str = extract_update_date(txt, now)
                        candidates.append((prio, d_obj, d_str, src_name, info))
                except Exception as e:
                    print(f"[DL SRC ERR] {rid} ({src_name}): {e}")

            # Step 3: slow Playwright bergfex fallback ONLY if neither fast source returned data
            if not candidates and rid in BERGFEX_FALLBACK_DL:
                try:
                    bf_html = get_page(BERGFEX_FALLBACK_DL[rid], pw_first=True, wait_ms=2000)
                    info = parse_snow_dl(bf_html)
                    if info:
                        txt = html_to_text(bf_html)
                        d_obj, d_str = extract_update_date(txt, now)
                        candidates.append((3, d_obj, d_str, "bergfex", info))
                except Exception as e:
                    print(f"[DL SRC ERR] {rid} (bergfex): {e}")

            if candidates:
                # Pick the candidate with the newest publication date;
                # tie-breaker: completeness (has lifts+snow) then source priority (official > bergfex > skiresort.at)
                def sort_key(item):
                    prio, d_obj, d_str, src_name, info = item
                    has_date = 1 if d_obj is not None else 0
                    date_ord = d_obj.toordinal() if d_obj is not None else 0
                    completeness = len(info)
                    return (has_date, date_ord, completeness, -prio)

                best_prio, best_d_obj, best_d_str, best_src, best_info = max(candidates, key=sort_key)
                date_label = best_d_str if best_d_str else f"{now.day:02d}.{now.month:02d}.{now.year} (checked)"
                update_diff_dl(r, best_info, now, src_label=best_src, pub_date=date_label)
                for k in ("snowM", "snowV", "open", "lifts"):
                    if k in best_info:
                        r[k] = best_info[k]
                if "open" in best_info:
                    r["status"] = "open" if best_info["open"] > 0 else "closed"
                r["snowSource"] = best_src
                r["snowDate"] = date_label
                # Rebuild note from live stats + baseNote + promo so text never stays stale
                _base_ru = (r.get("baseNote") or {}).get("ru", "")
                _base_en = (r.get("baseNote") or {}).get("en", "")
                r["note"] = {
                    "ru": f"{r.get('open',0)}/{r.get('lifts',0)} подъёмников, снег {r.get('snowM',0)}/{r.get('snowV',0)} см. {_base_ru}".strip(),
                    "en": f"{r.get('open',0)}/{r.get('lifts',0)} lifts, snow {r.get('snowM',0)}/{r.get('snowV',0)} cm. {_base_en}".strip(),
                }
                print(f"[DL OK] {rid} via {best_src} ({date_label}): {best_info}")
            else:
                print(f"[DL MISS] {rid}: no data from official / bergfex / skiresort.at")

        for r in data.get("xc", []):
            off_url = OFFICIAL_URLS_XC.get(r["id"])
            if not off_url: continue
            try:
                info = parse_km_xc(get_page(off_url))
                if "openKm" in info:
                    old_km = r.get("openKm") or 0
                    if info["openKm"] != old_km:
                        d = info["openKm"] - old_km
                        r["chg"] = "ok" if d > 0 else "bad"
                        r["chgText"] = {"ru": f"({now.day:02d}.{now.month:02d}) Со вчера: {old_km} → {info['openKm']} км ({d:+d})", "en": f"({now.day:02d}.{now.month:02d}) Since yesterday: {old_km} → {info['openKm']} km ({d:+d})"}
                    r["openKm"], r["kmKnown"] = info["openKm"], True
            except Exception as e:
                print(f"[XC MISS] {r['id']}: {e}")

        for c in data.get("cinema", []):
            base_url = c.get("tickets", "").split("?")[0]
            c["tickets"] = f"{base_url}?date={today_iso}" if "cineplexx.at" in base_url else base_url
            try:
                html = fetch_html_smart(c["tickets"], pw_browser=pw_browser, use_pw_first=True, wait_ms=2500, wait_networkidle=("cineplexx.at" in base_url))
                parsed = parse_cineplexx_dom(html)
                if len(parsed) >= 2:
                    c["movies"] = parsed
                    print(f"[CINEMA OK] {c['id']}: {len(parsed)} movies")
                elif len(parsed) == 1:
                    print(f"[CINEMA KEEP] {c['id']}: only 1 movie parsed, keeping previous {len(c.get('movies', []))}")
                else:
                    print(f"[CINEMA KEEP] {c['id']}: 0 movies parsed (len={len(html)}), keeping previous {len(c.get('movies', []))}")
            except Exception as e:
                print(f"[CINEMA MISS] {c['id']}: {e}")
    finally:
        if pw_browser: pw_browser.close()
        if pw_ctx: pw_ctx.stop()

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[OK] Saved {DATA_FILE} ({today_iso} {time_str}) in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
