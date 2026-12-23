import datetime
import re
from pathlib import Path
import requests

INDEX_FILE = Path("index.html")

RESORT_COORDS = {
    "corona": (47.583, 16.017),
    "moenich": (47.533, 16.033),
    "stuhleck": (47.575, 15.790),
    "zauberberg": (47.630, 15.830),
    "annaberg": (47.872, 15.377),
    "puchberg": (47.787, 15.908),
    "brunnalm": (47.636, 15.495),
    "hauereck": (47.495, 15.698),
    "niederalpl": (47.682, 15.479),
    "gemeindealpe": (47.805, 15.276),
    "buergeralpe": (47.777, 15.318),
    "lackenhof": (47.868, 15.164),
    "hochkar": (47.721, 14.908),
}

WMO_CODES = {
    0: ("☀️ Ясно", "☀️ Clear"),
    1: ("🌤️ Малооблачно", "🌤️ Mostly clear"),
    2: ("⛅ Переменная облачность", "⛅ Partly cloudy"),
    3: ("☁️ Пасмурно", "☁️ Overcast"),
    45: ("🌫️ Туман", "🌫️ Fog"),
    48: ("🌫️ Изморозь", "🌫️ Rime fog"),
    71: ("🌨️ Небольшой снег", "🌨️ Light snow"),
    73: ("🌨️ Снег", "🌨️ Snow"),
    75: ("❄️ Сильный снег", "❄️ Heavy snow"),
    77: ("❄️ Снежные зёрна", "❄️ Snow grains"),
    85: ("🌨️ Снегопад", "🌨️ Snow showers"),
    86: ("❄️ Сильный снегопад", "❄️ Heavy snow showers"),
}


def fetch_weather(lat: float, lon: float) -> dict | None:
    """Fetch today's forecast from Open-Meteo (free, no API key required)."""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,snowfall_sum,wind_speed_10m_max",
        "timezone": "Europe/Vienna",
        "forecast_days": 1,
    }
    try:
        r = requests.get(url, params=params, timeout=15)
        r.raise_for_status()
        d = r.json()["daily"]
        code = int(d["weather_code"][0])
        desc_ru, desc_en = WMO_CODES.get(code, ("☁️ Облачно", "☁️ Cloudy"))
        return {
            "t_min": round(d["temperature_2m_min"][0]),
            "t_max": round(d["temperature_2m_max"][0]),
            "snowfall": round(d["snowfall_sum"][0], 1),
            "wind": round(d["wind_speed_10m_max"][0]),
            "desc_ru": desc_ru,
            "desc_en": desc_en,
        }
    except Exception as e:
        print(f"Weather fetch failed for ({lat}, {lon}): {e}")
        return None


def update_header_dates(html: str, today: datetime.date) -> str:
    """Update the displayed date strings in <title> and RU/EN I18N headers."""
    ru_months = [
        "", "января", "февраля", "марта", "апреля", "мая", "июня",
        "июля", "августа", "сентября", "октября", "ноября", "декабря",
    ]
    ru_days = [
        "понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"
    ]
    en_date = today.strftime("%A, %B %d, %Y").replace(" 0", " ")
    ru_date = f"{ru_days[today.weekday()]}, {today.day} {ru_months[today.month]} {today.year}"

    html = re.sub(
        r"(<title>.*?—\s*)\d{4}-\d{2}-\d{2}(</title>)",
        rf"\g<1>{today.isoformat()}",
        html,
    )
    html = re.sub(
        r'(upd:\s*"Обновлено:\s*)[^"]+(\s*·[^"]*")',
        rf"\g<1>{ru_date}",
        html,
    )
    html = re.sub(
        r'(upd:\s*"Updated:\s*)[^"]+(\s*·[^"]*")',
        rf"\g<1>{en_date}",
        html,
    )
    return html


def update_weather_notes(html: str) -> str:
    """Appends or refreshes a compact daily weather line inside each resort's note."""
    for resort_id, (lat, lon) in RESORT_COORDS.items():
        w = fetch_weather(lat, lon)
        if not w:
            continue

        snow_ru = f", снег +{w['snowfall']} см" if w["snowfall"] > 0 else ""
        snow_en = f", +{w['snowfall']} cm snow" if w["snowfall"] > 0 else ""
        weather_ru = f" | Погода: {w['desc_ru']}, {w['t_min']}…{w['t_max']}°C, ветер {w['wind']} км/ч{snow_ru}"
        weather_en = f" | Weather: {w['desc_en']}, {w['t_min']}…{w['t_max']}°C, wind {w['wind']} km/h{snow_en}"

        pattern = rf'(id:"{resort_id}".*?note:\{{ru:")([^"]*)(",en:")([^"]*)("}})'
        match = re.search(pattern, html, flags=re.DOTALL)
        if not match:
            continue

        ru_base = match.group(2).split(" | Погода:")[0]
        en_base = match.group(4).split(" | Weather:")[0]
        new_block = f"{match.group(1)}{ru_base}{weather_ru}{match.group(3)}{en_base}{weather_en}{match.group(5)}"
        html = html[: match.start()] + new_block + html[match.end() :]
        print(f"Updated weather for {resort_id}: {w['t_min']}..{w['t_max']}°C, {w['desc_en']}")

    return html


def main():
    if not INDEX_FILE.exists():
        raise FileNotFoundError(f"{INDEX_FILE} not found in repository root.")

    html = INDEX_FILE.read_text(encoding="utf-8")
    today = datetime.date.today()

    html = update_header_dates(html, today)
    html = update_weather_notes(html)

    INDEX_FILE.write_text(html, encoding="utf-8")
    print(f"Successfully updated {INDEX_FILE} for {today.isoformat()}.")


if __name__ == "__main__":
    main()
