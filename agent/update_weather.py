#!/usr/bin/env python3
"""Aam Awam weather agent: hourly forecasts for Pakistani and key world cities
from Open-Meteo (free, no API key), written to data/weather.json.

Run from the repository root: python agent/update_weather.py
"""
import json
import os
import sys
from datetime import datetime, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "weather.json")

CITIES = [
    {"en": "Karachi",    "ur": "کراچی",     "lat": 24.8607, "lon": 67.0011, "pk": True},
    {"en": "Lahore",     "ur": "لاہور",     "lat": 31.5204, "lon": 74.3587, "pk": True},
    {"en": "Islamabad",  "ur": "اسلام آباد", "lat": 33.6844, "lon": 73.0479, "pk": True},
    {"en": "Peshawar",   "ur": "پشاور",     "lat": 34.0151, "lon": 71.5249, "pk": True},
    {"en": "Quetta",     "ur": "کوئٹہ",     "lat": 30.1798, "lon": 66.9750, "pk": True},
    {"en": "Multan",     "ur": "ملتان",     "lat": 30.1575, "lon": 71.5249, "pk": True},
    {"en": "Gilgit",     "ur": "گلگت",      "lat": 35.9208, "lon": 74.3144, "pk": True},
    {"en": "Dubai",      "ur": "دبئی",      "lat": 25.2048, "lon": 55.2708, "pk": False},
    {"en": "London",     "ur": "لندن",      "lat": 51.5074, "lon": -0.1278, "pk": False},
]

# Open-Meteo WMO weather codes -> icon + bilingual condition
CODES = [
    ((0,),                 "☀️", "Clear",         "صاف"),
    ((1, 2),               "⛅", "Partly cloudy", "جزوی ابر آلود"),
    ((3,),                 "☁️", "Cloudy",        "ابر آلود"),
    ((45, 48),             "🌫️", "Fog",           "دھند"),
    ((51, 53, 55, 56, 57), "🌦️", "Drizzle",       "پھوار"),
    ((61, 63, 65, 66, 67, 80, 81, 82), "🌧️", "Rain", "بارش"),
    ((71, 73, 75, 77, 85, 86), "🌨️", "Snow",      "برف باری"),
    ((95, 96, 99),         "⛈️", "Thunderstorm",  "آندھی و طوفان"),
]


def describe(code):
    for codes, ico, en, ur in CODES:
        if code in codes:
            return ico, en, ur
    return "🌡️", "—", "—"


def main():
    lats = ",".join(str(c["lat"]) for c in CITIES)
    lons = ",".join(str(c["lon"]) for c in CITIES)
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={lats}&longitude={lons}"
           "&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
           "&forecast_days=4&timezone=auto")
    try:
        resp = requests.get(url, timeout=25)
        resp.raise_for_status()
        results = resp.json()
        if isinstance(results, dict):
            results = [results]
    except Exception as exc:
        print(f"[weather] Fetch failed ({exc}) — keeping previous data/weather.json untouched.", flush=True)
        sys.exit(0)

    cities, fog_cities = [], []
    for city, res in zip(CITIES, results):
        code = int(res["current"]["weather_code"])
        ico, en_c, ur_c = describe(code)
        daily = res["daily"]
        days = []
        for i in range(1, min(4, len(daily["time"]))):
            d_ico, _, _ = describe(int(daily["weather_code"][i]))
            rain = (daily.get("precipitation_probability_max") or [None] * 4)[i]
            days.append({"d": daily["time"][i], "ico": d_ico,
                         "hi": round(daily["temperature_2m_max"][i]),
                         "lo": round(daily["temperature_2m_min"][i]),
                         "rain": None if rain is None else round(rain)})
        cities.append({
            "en": city["en"], "ur": city["ur"],
            "t": round(res["current"]["temperature_2m"]),
            "hi": round(daily["temperature_2m_max"][0]),
            "lo": round(daily["temperature_2m_min"][0]),
            "feels": round(res["current"].get("apparent_temperature", res["current"]["temperature_2m"])),
            "hum": round(res["current"].get("relative_humidity_2m", 0)) or None,
            "wind": round(res["current"].get("wind_speed_10m", 0)),
            "days": days,
            "ico": ico, "c": {"en": en_c, "ur": ur_c},
        })
        if city["pk"] and code in (45, 48):
            fog_cities.append(city)

    advisory = None
    if fog_cities:
        en_list = ", ".join(c["en"] for c in fog_cities)
        ur_list = "، ".join(c["ur"] for c in fog_cities)
        advisory = {
            "en": f"⚠️ Fog reported around {en_list} — expect poor visibility on motorways; use fog lights and keep distance.",
            "ur": f"⚠️ {ur_list} کے گرد و نواح میں دھند — موٹر ویز پر حدِ نگاہ کم، فوگ لائٹس استعمال کریں اور فاصلہ رکھیں۔",
        }

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {"updated": datetime.now(timezone.utc).isoformat(), "cities": cities}
    if advisory:
        payload["advisory"] = advisory
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print(f"[weather] Wrote {OUT} for {len(cities)} cities.", flush=True)


if __name__ == "__main__":
    main()
