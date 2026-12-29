#!/usr/bin/env python3
"""
Fully automated daily updater for Vienna Winter & Cinema Dashboard (v5.5).
Reads and writes ONLY data.json (clean separation of data from index.html).

Updates automatically on every run:
  1. meta.updatedAt (RU/EN) & meta.updatedIso (Europe/Vienna).
  2. Live daytime (08:00-16:00) weather from Open-Meteo for ALL 34 resort/spa locations.
  3. Downhill resorts (dl):
       - Primary: official resort website (urllib first, Playwright fallback).
       - Fallback: bergfex.com/schneebericht/ (via Playwright Chromium).
       - Improved regexes + short diagnostic snippet for any KEEP resort.
  4. Cross-Country trails (xc):
       - Removed dead wechsel-loipe.at domain to avoid DNS timeouts.
       - Official working URLs -> bergfex.com/langlaufen/ (via Playwright).
       - Improved regexes + short diagnostic snippet for any KEEP trail.
  5. Calendar & text rules for dl and spa (with (DD.MM) prefix).
  6. Cinema (cinema): refreshes ?date=YYYY-MM-DD in Cineplexx ticket links AND
     dynamically scrapes live movies & showtimes via Playwright (DOM + JSON-LD fallback)
     with cookie-banner dismissal, networkidle wait for SPA, and diagnostic log on KEEP.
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

# Official resort snow/lift status pages (tried FIRST before bergfex fallback)
OFFICIAL_URLS_DL = {
    "corona": "https://www.wexlarena.at/de/service-infos/service/wetterwebcam",
    "moenich": "https://www.erlebnisalm.com/wetter-webcam",
    "stuhleck": "https://www.stuhleck.at/de/skigebiet/schneebericht",
    "zauberberg": "https://www.semmering.com/en/webcams/",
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

# Bergfex fallback URLs (fetched via Playwright Chromium to bypass 403)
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

# Dead wechsel-loipe.at removed so Wechsel trails go straight to bergfex-pw without DNS timeouts
OFFICIAL_URLS_XC = {
    "staegyd": "https://www.staegyd.at/langlaufen",
    "annaberg_xc": "https://www.annaberg.info/langlaufen",
    "mariazell_xc": "https://www.mariazellerland-blog.at/",
    "hochreit": "https://www.goestling-hochkar.at/langlaufen",
    "lackenhof_xc": "https://www.oetscher.at/langlaufen",
    "puchberg_xc": "https://www.puchberg.at/langlaufen",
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


def debug_snippet(page: str, keywords=("Lifte", "Berg", "Tal", "cm", "Loipen", "km"), max_len=160) -> str:
    """Returns a short snippet around the first matching keyword for log diagnostics."""
    txt = html_to_text(page)
    for kw in keywords:
        idx = txt.lower().find(kw.lower())
        if idx != -1:
            start = max(0, idx - 20)
            end = min(len(txt), idx + max_len)
            return f"[{kw}] " + re.sub(r"\s+", " ", txt[start:end])[:max_len]
    return f"[len={len(txt)}] " + re.sub(r"\s+", " ", txt[:max_len])


def fetch_html_urllib(url: str, timeout: int = 12) -> str:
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


def fetch_html_playwright(pw_browser, url: str, wait_ms: int = 1500, timeout_ms: int = 20000, wait_networkidle: bool = False) -> str:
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
        page.wait_for_timeout(500)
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
    req = urllib.request.Request(url, headers={"User-Agent": "vienna-winter-dashboard/5.5"})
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
    """Broader regexes for snow depth and lift counts across official pages & bergfex."""
    res = {}
    text = html_to_text(page)

    # Mountain snow (allow up to 60 chars between label and cm value)
    m = re.search(r"(?:Berg|Mountain|Gipfel|Schneehöhe\s*Berg)[^0-9]{0,60}?(\d{1,3})\s*cm", text, re.IGNORECASE)
    if m:
        res["snowM"] = int(m.group(1))

    # Valley snow
    m = re.search(r"(?:Tal|Valley|Ort|Schneehöhe\s*Tal)[^0-9]{0,60}?(\d{1,3})\s*cm", text, re.IGNORECASE)
    if m:
        res["snowV"] = int(m.group(1))

    # Lifts: "6 / 11", "6 von 11", "6 of 11", "Offene Lifte 6/11", or "6 Lifte ... von 11"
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
    # "65 / 100 km", "65 von 100 km"
    m = re.search(r"(?:Loipen|Gesamt|Total|Trails|präpariert|offen)[^0-9]{0,50}?(\d{1,3}(?:[.,]\d)?)\s*(?:/|von|of)\s*(\d{1,3})\s*km", text, re.IGNORECASE)
    if m:
        return {"openKm": int(round(float(m.group(1).replace(",", "."))))}
    # Fallback: "65 km gespurt/offen/präpariert"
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

    cards = soup.select("article, [class*='movie-card'], [class*='MovieCard'], [class*='film-item'], [class*='movie-row'], [data-movie]")
    for card in cards:
        h = card.find(["h2", "h3", "h4", "a"])
        if not h:
            continue
        title = h.get_text(" ", strip=True)
        if not title or len(title) < 2 or len(title) > 90 or title.lower() in seen:
            continue
        raw = card.get_text(" ", strip=True)
        times = sorted(set(re.findall(r"\b([01]?\d|2[0-3]):[0-5]\d\b", raw)))
        if not times:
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
                wait_ms=4000,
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
    now = datetime.now(TZ)
    today_iso = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M CET")
    ru_date = f"{RU_WEEKDAYS[now.weekday()]}, {now.day} {RU_MONTHS[now.month]} {now.year}, {time_str}"
    en_date = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {time_str}"

    print(f"Updater v5.5 | BS4={HAS_BS4} | Playwright={HAS_PLAYWRIGHT}")

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    data["meta"]["version"] = "v5.5"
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

    # Start ONE shared Playwright Chromium instance for DL, XC & Cinema
    pw_ctx = None
    pw_browser = None
    if HAS_PLAYWRIGHT:
        try:
            pw_ctx = sync_playwright().start()
            pw_browser = pw_ctx.chromium.launch(headless=True)
            print("[PW] Playwright Chromium started (shared for DL/XC/Cinema)")
        except Exception as e:
            print(f"[PW WARN] Playwright unavailable, using urllib only: {e}")

    cache = {}
    def get_page(url: str, use_pw_first: bool = False) -> str:
        if url not in cache:
            cache[url] = fetch_html_smart(url, pw_browser=pw_browser, use_pw_first=use_pw_first, wait_ms=1500)
            time.sleep(0.3)
        return cache[url]

    try:
        # 2. Downhill resorts: Official site first -> Bergfex (via Playwright) fallback
        for r in data.get("dl", []):
            rid = r["id"]
            info = {}
            src = ""
            last_html = ""

            off_url = OFFICIAL_URLS_DL.get(rid)
            if off_url:
                try:
                    last_html = get_page(off_url, use_pw_first=False)
                    info = parse_snow_dl(last_html)
                    if info:
                        src = "official"
                except Exception as e:
                    print(f"[DL OFF MISS] {rid}: {e}")

            if not info and rid in SNOW_URLS_DL:
                try:
                    last_html = get_page(SNOW_URLS_DL[rid], use_pw_first=True)
                    info = parse_snow_dl(last_html)
                    if info:
                        src = "bergfex-pw"
                except Exception as e:
                    print(f"[DL BF MISS] {rid}: {e}")

            if info:
                for k in ("snowM", "snowV", "open", "lifts"):
                    if k in info:
                        r[k] = info[k]
                if "open" in info:
                    r["status"] = "open" if info["open"] > 0 else "closed"
                print(f"[DL OK:{src}] {rid}: {info}")
            else:
                snip = debug_snippet(last_html) if last_html else "no html"
                print(f"[DL KEEP] {rid}: keeping {r['open']}/{r['lifts']}, {r['snowM']}/{r['snowV']} cm | {snip}")

        # 3. Cross-Country trails: Official site first -> Bergfex (via Playwright) fallback
        for r in data.get("xc", []):
            rid = r["id"]
            info = {}
            src = ""
            last_html = ""

            off_url = OFFICIAL_URLS_XC.get(rid)
            if off_url:
                try:
                    last_html = get_page(off_url, use_pw_first=False)
                    info = parse_km_xc(last_html)
                    if info:
                        src = "official"
                except Exception as e:
                    print(f"[XC OFF MISS] {rid}: {e}")

            if not info and rid in SNOW_URLS_XC:
                try:
                    last_html = get_page(SNOW_URLS_XC[rid], use_pw_first=True)
                    info = parse_km_xc(last_html)
                    if info:
                        src = "bergfex-pw"
                except Exception as e:
                    print(f"[XC BF MISS] {rid}: {e}")

            if "openKm" in info:
                r["openKm"], r["kmKnown"] = info["openKm"], True
                print(f"[XC OK:{src}] {rid}: {info}")
            else:
                snip = debug_snippet(last_html, keywords=("Loipen", "km", "gespurt", "offen")) if last_html else "no html"
                print(f"[XC KEEP] {rid}: keeping {r.get('openKm')} km | {snip}")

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
    print(f"[OK] Saved {DATA_FILE} ({today_iso} {time_str})")


if __name__ == "__main__":
    main()
