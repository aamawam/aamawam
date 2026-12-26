#!/usr/bin/env python3
"""Aam Awam rates agent: gold, silver and the dollar from free market quotes
(Stooq CSV, no API key), converted to Pakistani rupees per tola, merged with
the owner-maintained grocery list, written to data/rates.json.

Run from the repository root: python agent/update_rates.py
"""
import csv
import io
import json
import os
import sys
from datetime import datetime, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "rates.json")
GROCERY = os.path.join(ROOT, "data", "manual", "grocery.json")

CURRENCY_API = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"
STOOQ_ONE = "https://stooq.com/q/l/?s={sym}&f=sd2t2ohlcv&h&e=csv"
GRAMS_PER_OZT = 31.1034768
GRAMS_PER_TOLA = 11.6638038
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 AamAwamAgent/1.0 (+https://www.aamawam.com)"}


def log(msg):
    print(f"[rates] {msg}", flush=True)


def fetch_quotes():
    """usd->pkr, gold and silver in USD per troy ounce, from free no-key sources."""
    try:  # primary: fawazahmed0 currency-api on jsDelivr (xau/xag are ounces per USD)
        r = requests.get(CURRENCY_API, headers=UA, timeout=25)
        r.raise_for_status()
        usd = r.json()["usd"]
        return {"usdpkr": float(usd["pkr"]),
                "xauusd": 1.0 / float(usd["xau"]),
                "xagusd": 1.0 / float(usd["xag"])}
    except Exception as exc:
        log(f"currency-api failed ({exc}); trying stooq.")
    quotes = {}
    for sym in ("xauusd", "xagusd", "usdpkr"):
        resp = requests.get(STOOQ_ONE.format(sym=sym), headers=UA, timeout=25)
        resp.raise_for_status()
        for row in csv.DictReader(io.StringIO(resp.text)):
            close = (row.get("Close") or "").strip()
            if close and close != "N/D":
                quotes[sym] = float(close)
    return quotes


def per_tola_pkr(usd_per_ozt, usd_pkr):
    return usd_per_ozt / GRAMS_PER_OZT * GRAMS_PER_TOLA * usd_pkr


def fmt_rs(value, decimals=0):
    return f"Rs {value:,.{decimals}f}"


def change(curr, prev):
    """Direction flag and signed change string against the previous run."""
    if prev is None:
        return 0, "—"
    diff = curr - prev
    if abs(diff) < 0.005:
        return 0, "0.00" if curr < 1000 else "0"
    sign = "+" if diff > 0 else "−"
    body = f"{abs(diff):,.2f}" if curr < 1000 else f"{abs(diff):,.0f}"
    return (1 if diff > 0 else -1), f"{sign}{body}"


def previous_values():
    """Numeric values from the last rates.json, keyed by the row's English name."""
    try:
        with open(OUT, encoding="utf-8") as fh:
            old = json.load(fh)
        prev = {}
        for row in old.get("metals", []):
            digits = row.get("v", "").replace("Rs", "").replace(",", "").strip()
            try:
                prev[row["en"]] = float(digits)
            except ValueError:
                pass
        return prev
    except Exception:
        return {}


def main():
    try:
        quotes = fetch_quotes()
        xau, xag, usdpkr = quotes["xauusd"], quotes["xagusd"], quotes["usdpkr"]
    except Exception as exc:
        log(f"Quote fetch failed ({exc}) — keeping the previous data/rates.json untouched.")
        sys.exit(0)

    gold = per_tola_pkr(xau, usdpkr)
    silver = per_tola_pkr(xag, usdpkr)
    prev = previous_values()

    rows = [
        ("Gold (24k, per tola)", "سونا (24 قیراط، فی تولہ)", gold, 0),
        ("Silver (per tola)", "چاندی (فی تولہ)", silver, 0),
        ("US Dollar (market)", "امریکی ڈالر (مارکیٹ)", usdpkr, 2),
    ]
    metals = []
    for en, ur, value, decimals in rows:
        d, chg = change(value, prev.get(en))
        metals.append({"en": en, "ur": ur, "v": fmt_rs(value, decimals), "d": d, "chg": chg})

    staples = []
    try:
        with open(GROCERY, encoding="utf-8") as fh:
            staples = json.load(fh).get("staples", [])
    except Exception as exc:
        log(f"No grocery list merged ({exc}).")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {"updated": datetime.now(timezone.utc).isoformat(), "metals": metals, "staples": staples}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    log(f"Wrote {OUT}: gold {fmt_rs(gold)}, silver {fmt_rs(silver)}, USD {fmt_rs(usdpkr, 2)} per tola/unit.")


if __name__ == "__main__":
    main()
