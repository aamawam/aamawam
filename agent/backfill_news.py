#!/usr/bin/env python3
"""Backfill data/archive/news.json with headlines from the site's agreed sources
for recent weeks, using the GDELT news index (free, no key). Every item passes
the SAME editorial policy and routing as the hourly agent: credited source with
link, ISPR-only rule for army news, Pakistan-relevance gates, no vulgar or
off-topic content. Run from the repository root (or via the backfill workflow).
"""
import json
import os
import sys
from datetime import datetime, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_news as U  # noqa: E402  (shared config, filters and classifiers)

ARCH = os.path.join(U.ROOT, "data", "archive", "news.json")
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
START = "20261201000000"          # populate December history
DOMAINS = [
    ("Dawn", "dawn.com"),
    ("The Express Tribune", "tribune.com.pk"),
    ("Business Recorder", "brecorder.com"),
    ("Geo News", "geo.tv"),
    ("The News", "thenews.com.pk"),
    ("APP", "app.com.pk"),
    ("BBC", "bbc.com"),
    ("Al Jazeera", "aljazeera.com"),
    ("Reuters", "reuters.com"),
    ("The Guardian", "theguardian.com"),
    ("Nikkei Asia", "asia.nikkei.com"),
    ("Arab News", "arabnews.com"),
    ("Anadolu Agency", "aa.com.tr"),
    ("Phys.org", "phys.org"),
]


def fetch_domain(dom):
    """GDELT rate-limits aggressively; space requests out and retry on 429."""
    import time
    p = {"query": f"domain:{dom} sourcelang:english", "mode": "artlist",
         "maxrecords": 250, "format": "json", "sort": "datedesc",
         "startdatetime": START,
         "enddatetime": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")}
    last = None
    for attempt in range(5):
        try:
            r = requests.get(GDELT, params=p, headers=U.UA, timeout=60)
            r.raise_for_status()
            time.sleep(12)
            return r.json().get("articles", [])
        except Exception as exc:
            last = exc
            time.sleep(45)
    raise last


def main():
    with open(U.CONFIG, encoding="utf-8") as fh:
        cfg = json.load(fh)
    pol = U.load_editorial()
    try:
        with open(ARCH, encoding="utf-8") as fh:
            items = json.load(fh).get("items", [])
    except Exception:
        items = []
    known = {i.get("url") for i in items}
    seen = {U.norm_title(i["t"]) for i in items if isinstance(i.get("t"), str)}
    added = 0
    for src, dom in DOMAINS:
        try:
            arts = fetch_domain(dom)
        except Exception as exc:
            print(f"[backfill] SKIP {dom}: {exc}", flush=True)
            continue
        kept = 0
        for a in arts:
            title = U.strip_html(a.get("title", ""))
            url = a.get("url", "")
            if not title or len(title) < 20 or not url or url in known:
                continue
            key = U.norm_title(title)
            if not key or key in seen:
                continue
            try:
                date = datetime.strptime(a.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except Exception:
                continue
            text = title
            if U.editorial_verdict(text, pol) != "ok":
                continue                      # no model screening here: when in doubt, leave it out
            if "ispr.gov.pk" not in url and U.contains_any(text, pol.get("army_subjects", [])):
                continue                      # army news only from the official source (ISPR)
            pak = U.contains_any(text, cfg.get("pak_markers", []))
            offtopic = U.contains_any(text, cfg.get("offtopic_markers", []))
            topic = U.classify_topic(text, cfg["topic_keywords"]) if pak else None
            section = U.classify_section(text, cfg["section_keywords"])
            if offtopic:
                section = "world"
                topic = None
            elif section == "pakistan" and not pak:
                section = "world"
            elif section == "world" and topic and pak:
                section = "pakistan"
            cat = (cfg["topic_labels"].get(topic, {}) or cfg["section_labels"][section])["en"] \
                if topic else cfg["section_labels"][section]["en"]
            it = {"cat": cat, "t": title, "s": "", "src": src, "url": url,
                  "date": date.isoformat(), "sec": section, "lang": "en"}
            if topic:
                it["top"] = topic
            items.append(it)
            known.add(url)
            seen.add(key)
            added += 1
            kept += 1
        print(f"[backfill] OK {dom}: +{kept}", flush=True)
    items.sort(key=lambda i: i.get("date", ""), reverse=True)
    os.makedirs(os.path.dirname(ARCH), exist_ok=True)
    with open(ARCH, "w", encoding="utf-8") as fh:
        json.dump({"updated": datetime.now(timezone.utc).isoformat(), "items": items}, fh,
                  ensure_ascii=False, indent=1)
    print(f"[backfill] Archive now holds {len(items)} items (+{added} new).", flush=True)


if __name__ == "__main__":
    main()
