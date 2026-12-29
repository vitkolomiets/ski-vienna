#!/usr/bin/env python3
"""
Fast & reliable daily updater for Vienna Winter & Cinema Dashboard (v5.6).
Reads and writes ONLY data.json (clean separation of data from index.html).

Key changes in v5.6:
  1. Removed bergfex.com completely (Cloudflare Bot Challenge + 429 on GitHub Actions).
     Runs in ~35–60 seconds instead of 3:30.
  2. Weather (Open-Meteo API) for ALL 34 resort/spa locations.
  3. Downhill resorts (dl) & Cross-Country (xc):
     - Queries official resort websites directly (urllib first, Playwright fallback).
     - Removed slow/timing-out semmering.com/en/webcams/ and dead wechsel-loipe.at.
     - Keeps previous values cleanly if an official site doesn't expose snow/lift numbers.
  4. Calendar & text rules for dl and spa (with (DD.MM) prefix).
  5. Cinema (cinema): refreshes ?date=YYYY-MM-DD in Cineplexx ticket links AND
     scrapes live movies & showtimes via Playwright with:
     - Haydn Kino DOM parser (confirmed working).
     - Improved universal Cineplexx DOM + JSON-LD + embedded-state parser for the
       already-loaded ~260KB HTML pages.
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

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

DATA_FILE = "data.json"
TZ = ZoneInfo("Europe/Vienna")

# Official resort snow/lift status pages (no bergfex, no timing-out semmering webcams)
OFFICIAL_URLS_DL = {
    "corona": "https://www.wexlarena.at/de/service-infos/service/wetterwebcam",
    "moenich": "https://www.erlebnisalm.com/wetter-webcam",
    "stuhleck": "https://www.stuhleck.at/de/skigebiet/schneebericht",
    "annaberg": "https://www.annaberg.info/schneebericht",
    "puchberg": "https://www.schneebergsesselbahn.at/",
    "brunnalm": "https://www.brunnalm-hoheveitsch.at/",
    "hauereck": "https://www.hauereck.com/",
    "niederalpl": "https://www.niederalpl.at/",
    "gemeindealpe": "https://www.gemeindealpe.at/wetter-webcams",
    "buergeralpe": "https://www.buergeralpe.at/winter/",
    "lackenhof": "https://www.oetscher.at/wetter-webcams",
    "hochkar": "https://www.hochkar.com/wetter-webcams",
}

# Official working Cross-Country pages (no dead wechsel-loipe.at, no bergfex)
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
    req = urllib.request.Request(url, headers={"User-Agent": "vienna-winter-dashboard/5.6"})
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

    m = re.search(r"(?:Berg|Mountain|Gipfel|Schneehöhe\s*Berg)[^0-9]{0,60}?(\d{1,3})\s*cm", text, re.IGNORECASE)
    if m:
        res["snowM"] = int(m.group(1))

    m = re.search(r"(?:Tal|Valley|Ort|Schneehöhe\s*Tal)[^0-9]{0,60}?(\d{1,3})\s*cm", text, re.IGNORECASE)
    if m:
        res["snowV"] = int(m.group(1))

    m = re.search(r"(?:Offene\s+Lifte|Lifte\s+geöffnet|Anlagen|Lifte|Lifts)[^0-9]{0,50}?(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})", text, re.IGNORECASE)
    if m:
        res["open"], res["lifts"] = int(m.group(1)), int(m.group(2))
    else:
        m2 = re.search(r"(\d{1,2})\s*(?:/|von|of)\s*(\d{1,2})\s*(?:Lifte|Anlagen|Lifts)", text, re.IGNORECASE)
        if m2:
            res["open"], res["lifts"] = int(m2.group(1)), int(m2.group(2))
    return res


def parse_km_xc(page: str) -> dict:
    text = html_to_text(page)
    m = re.search(r"(?:Loipen|Gesamt|Total|Trails|präpariert|offen)[^0-9]{0,50}?(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if m:
        return {"openKm": int(round(float(m.group(1).replace(",", "."))))}
    m2 = re.search(r"(\d{1,3}(?:[.,]\d)?)\s*km\s*(?:gespurt|präpariert|offen|geöffnet)", text, re.IGNORECASE)
    if m2:
        return {"openKm": int(round(float(m2.group(1).replace(",", "."))))}
    return {}


def parse_cineplexx_dom(html: str) -> list:
    if not HAS_BS4:
        return []
    soup = BeautifulSoup(html, "html.parser")
    movies = []
    seen = set()

    # Broad selector covering Haydn + Cineplexx SPA cards
    cards = soup.select(
        "article, [class*='movie'], [class*='Movie'], [class*='film'], [class*='Film'], "
        "[class*='program'], [class*='showtime'], [data-movie], section > div"
    )
    for card in cards:
        h = card.find(["h2", "h3", "h4"])
        if not h:
            continue
        title = h.get_text(" ", strip=True)
        if not title or len(title) < 2 or len(title) > 90 or title.lower() in seen:
            continue
        if any(bad in title.lower() for bad in ("cookie", "newsletter", "filter", "suche", "search", "impressum", "datenschutz")):
            continue
        raw = card.get_text(" ", strip=True)
        times = sorted(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", raw)))
        if not times or len(times) > 15:
            continue
        seen.add(title.lower())
        kids, age = classify_kids(title, "", raw)
        showtimes = []
        for t in times:
            fmt = "3D" if "3D" in raw else "2D"
            if "OV" in raw:
                fmt += " OV"
            elif "OmU" in raw:
                fmt += " OmU"
            showtimes.append({"time": t, "format": fmt, "hall": {"ru": "", "en": ""}})
        movies.append({
            "title": title,
            "genres": ["animation", "family"] if kids else ["action"],
            "kids": kids,
            "age": age,
            "duration": "",
            "showtimes": showtimes,
        })
    return movies


def parse_json_ld_movies(html: str) -> list:
    if not HAS_BS4:
        return []
    soup = BeautifulSoup(html, "html.parser")
    by_title = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            payload = json.loads(script.string or "{}")
            items = payload if isinstance(payload, list) else payload.get("@graph", [payload])
            for it in items:
                if it.get("@type") in ("ScreeningEvent", "Movie"):
                    work = it.get("workPresented") or it
                    title = (work.get("name") or "").strip()
                    if not title:
                        continue
                    start = it.get("startDate", "")
                    t_str = start[11:16] if len(start) >= 16 else ""
                    kids, age = classify_kids(title, str(work.get("contentRating", "")), "")
                    entry = by_title.setdefault(title, {
                        "title": title,
                        "genres": ["animation", "family"] if kids else ["action"],
                        "kids": kids,
                        "age": age,
                        "duration": "",
                        "showtimes": []
                    })
                    if t_str and not any(s["time"] == t_str for s in entry["showtimes"]):
                        entry["showtimes"].append({
                            "time": t_str,
                            "format": "2D",
                            "hall": {"ru": "", "en": ""}
                        })
        except Exception:
            continue
    return [m for m in by_title.values() if m["showtimes"]]


def update_cinema_section(data: dict, today_iso: str, pw_browser=None):
    for c in data.get("cinema", []):
        base_url = c.get("tickets", "").split("?")[0]
        if "cineplexx.at" in base_url:
            c["tickets"] = f"{base_url}?date={today_iso}"
            fetch_url = c["tickets"]
        else:
            fetch_url = base_url

        html = ""
        try:
            html = fetch_html_smart(
                fetch_url,
                pw_browser=pw_browser,
                use_pw_first=True,
                wait_ms=2500,
                wait_networkidle=("cineplexx.at" in base_url),
            )
        except Exception as e:
            print(f"[CINEMA SKIP] {c['id']}: {e}")
            continue

        parsed = parse_cineplexx_dom(html)
        if parsed:
            c["movies"] = parsed
            print(f"[CINEMA DOM OK] {c['id']}: {len(parsed)} movies ({sum(1 for m in parsed if m['kids'])} kids)")
            continue

        parsed = parse_json_ld_movies(html)
        if parsed:
            c["movies"] = parsed
            print(f"[CINEMA LD OK] {c['id']}: {len(parsed)} movies ({sum(1 for m in parsed if m['kids'])} kids)")
        else:
            print(f"[CINEMA KEEP] {c['id']}: len={len(html)}, keeping previous {len(c.get('movies', []))}")


def apply_rules(data: dict, now: datetime):
    tag = f"({now.day:02d}.{now.month:02d}) "
    for r in data.get("dl", []):
        if "baseNote" in r:
            r["note"] = {
                "ru": f"{r['open']}/{r['lifts']} подъёмников, снег {r['snowM']}/{r['snowV']} см. {r['baseNote']['ru']}",
                "en": f"{r['open']}/{r['lifts']} lifts, snow {r['snowM']}/{r['snowV']} cm. {r['baseNote']['en']}"
            }
        if r.get("chgText", {}).get("ru"):
            r["chgText"]["ru"] = re.sub(r"^\(\d{2}\.\d{2}\)\s*", tag, r["chgText"]["ru"])
            r["chgText"]["en"] = re.sub(r"^\(\d{2}\.\d{2}\)\s*", tag, r["chgText"]["en"])
    for r in data.get("spa", []):
        if r.get("chgText", {}).get("ru"):
            r["chgText"]["ru"] = re.sub(r"^\(\d{2}\.\d{2}\)\s*", tag, r["chgText"]["ru"])
            r["chgText"]["en"] = re.sub(r"^\(\d{2}\.\d{2}\)\s*", tag, r["chgText"]["en"])


def main():
    t0 = time.time()
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M CET")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}"
    en_date = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {time_str}"

    print(f"Updater v5.6 (no bergfex) | BS4={HAS_BS4} | Playwright={HAS_PLAYWRIGHT}")

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    data["meta"]["version"] = "v5.6"
    data["meta"]["updatedIso"] = f"{today_iso} {time_str}"
    data["meta"]["updatedAt"] = {"ru": ru_date, "en": en_date}

    # 1. Weather (Open-Meteo API)
    for section in ("dl", "xc", "spa"):
        for r in data.get(section, []):
            try:
                slots, w_ru, w_en = fetch_weather(r["lat"], r["lon"], today_iso)
                if slots:
                    r["wxSlots"], r["wx"] = slots, {"ru": w_ru, "en": w_en}
            except Exception as e:
                print(f"[WX WARN] {r['id']}: {e}")

    # Start ONE shared Playwright Chromium instance for official fallbacks & Cinema
    pw_ctx = None
    pw_browser = None
    if HAS_PLAYWRIGHT:
        try:
            pw_ctx = sync_playwright().start()
            pw_browser = pw_ctx.chromium.launch(headless=True)
            print("[PW] Playwright Chromium started")
        except Exception as e:
            print(f"[PW WARN] Playwright unavailable, using urllib only: {e}")

    cache = {}
    def get_page(url: str) -> str:
        if url not in cache:
            cache[url] = fetch_html_smart(url, pw_browser=pw_browser, use_pw_first=False, wait_ms=1200)
            time.sleep(0.2)
        return cache[url]

    try:
        # 2. Downhill resorts (official sites only — fast, no Cloudflare delays)
        for r in data.get("dl", []):
            rid = r["id"]
            off_url = OFFICIAL_URLS_DL.get(rid)
            if not off_url:
                print(f"[DL KEEP] {rid}: no official URL configured")
                continue
            try:
                info = parse_snow_dl(get_page(off_url))
                if info:
                    for k in ("snowM", "snowV", "open", "lifts"):
                        if k in info:
                            r[k] = info[k]
                    if "open" in info:
                        r["status"] = "open" if info["open"] > 0 else "closed"
                    print(f"[DL OK:official] {rid}: {info}")
                else:
                    print(f"[DL KEEP] {rid}: keeping {r['open']}/{r['lifts']}, {r['snowM']}/{r['snowV']} cm")
            except Exception as e:
                print(f"[DL OFF MISS] {rid}: {e}")

        # 3. Cross-Country trails (official sites only)
        for r in data.get("xc", []):
            rid = r["id"]
            off_url = OFFICIAL_URLS_XC.get(rid)
            if not off_url:
                continue
            try:
                info = parse_km_xc(get_page(off_url))
                if "openKm" in info:
                    r["openKm"], r["kmKnown"] = info["openKm"], True
                    print(f"[XC OK:official] {rid}: {info}")
                else:
                    print(f"[XC KEEP] {rid}: keeping {r.get('openKm')} km")
            except Exception as e:
                print(f"[XC OFF MISS] {rid}: {e}")

        # 4. Calendar & text rules
        apply_rules(data, now)

        # 5. Cinema (reusing shared Playwright browser)
        update_cinema_section(data, today_iso, pw_browser=pw_browser)
    finally:
        if pw_browser:
            pw_browser.close()
        if pw_ctx:
            pw_ctx.stop()

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[OK] Saved {DATA_FILE} ({today_iso} {time_str}) in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
