#!/usr/bin/env python3
"""Aam Awam news agent: pulls credited RSS feeds, routes stories into sections,
tags hot topics, and writes data/news.json for the site.

Every story keeps its source name and link; summaries are the source's own
(as published). If GEMINI_API_KEY is set, top stories are also translated so
both language editions carry the same news; without it, each language edition
shows stories from feeds in that language.

EDITORIAL POLICY (agent/editorial.json — the agent's standing instructions):
 * Credited sources only; never invent, alter or exaggerate news (no fake news).
 * Nothing against Pakistan, the Pakistan Army / armed forces / state
   institutions, or the GCC countries and their kings, emirs and leaderships.
 * No vulgar, obscene or adult content; respect the social norms and laws of
   Pakistan and the Gulf.
 * Respectful, factual, neutral tone in all summaries and translations.
Enforced in editorial_verdict(): vulgar content is dropped outright; a story
that pairs a protected subject with derogatory language is dropped (or, when
GEMINI_API_KEY is set, screened by the model against the policy first).
When in doubt, leave it out.

Run from the repository root: python agent/update_news.py
"""
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import feedparser
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "agent", "feeds.json")
EDITORIAL = os.path.join(ROOT, "agent", "editorial.json")
OUT = os.path.join(ROOT, "data", "news.json")

SECTIONS = ["world", "pakistan", "business", "science", "agri", "kids"]
ARCHIVE = os.path.join(ROOT, "data", "archive", "agri.json")
PER_FEED = 18          # entries read per feed
PER_SECTION = 14       # stories kept per section per language
SUMMARY_CHARS = 620   # at least a readable paragraph; 'More' links to the source
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36 AamAwamAgent/1.0 (+https://www.aamawam.com; news digest with source attribution)"}


def log(msg):
    print(f"[news] {msg}", flush=True)


def strip_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def truncate(text, limit):
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + "…"


_KW_RE = {}


def _kw_re(word):
    """Whole-word match (Latin and Urdu), so 'ai' no longer matches 'Ukraine'
    and 'rabi' no longer matches 'Arabia'."""
    rex = _KW_RE.get(word)
    if rex is None:
        if re.search(r"[\u0600-\u06FF]", word):
            # Urdu: left word boundary only, so کرکٹر also matches کرکٹرز / کرکٹروں
            rex = re.compile(r"(?<!\w)" + re.escape(word))
        else:
            rex = re.compile(r"(?<!\w)" + re.escape(word.lower()) + r"(?!\w)")
        _KW_RE[word] = rex
    return rex


def contains_any(text, words):
    low = text.lower()
    return any(_kw_re(w).search(low) for w in words or [])


def classify_section(text, keywords):
    for sec in ("agri", "business", "science", "kids", "pakistan"):   # most specific first
        if contains_any(text, keywords.get(sec, [])):
            return sec
    return "world"


def classify_topic(text, topic_keywords):
    for topic, words in topic_keywords.items():
        if contains_any(text, words):
            return topic
    return None


ISPR_SRC = "ISPR (official)"
ISPR_HOME = "https://www.ispr.gov.pk/"


def fetch_ispr():
    """Official Pakistan Armed Forces press releases scraped from ispr.gov.pk
    (the site offers no RSS). Army-related news is carried ONLY from this
    official source; when the site cannot be reached, army items are simply
    not auto-published."""
    resp = requests.get(ISPR_HOME, headers=UA, timeout=30)
    resp.raise_for_status()
    page = resp.text
    items, seen = [], set()
    now = datetime.now(timezone.utc)
    for m in re.finditer(r'<a[^>]+href="([^"]*press-release[^"]*)"[^>]*>(.*?)</a>', page, re.I | re.S):
        url, title = m.group(1), strip_html(m.group(2))
        if not title or len(title) < 25 or url in seen:
            continue
        if url.startswith("/"):
            url = "https://www.ispr.gov.pk" + url
        seen.add(url)
        items.append({"cat": "", "t": title, "s": "", "src": ISPR_SRC,
                      "url": url, "date": now.isoformat()})
        if len(items) >= 6:
            break
    return items


def load_editorial():
    try:
        with open(EDITORIAL, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:
        log(f"editorial.json not loaded ({exc}) — using built-in minimal policy")
        return {"policy": [], "vulgar_block_en": [], "vulgar_block_ur": [],
                "sensitive_subjects": [], "derogatory_terms": []}


def editorial_verdict(text, pol):
    """'ok' to publish, 'drop' to reject, 'flag' for model screening."""
    low = text.lower()
    if any(w in low for w in pol.get("vulgar_block_en", [])) or \
       any(w in text for w in pol.get("vulgar_block_ur", [])):
        return "drop"
    subject = any(w in low or w in text for w in pol.get("sensitive_subjects", []))
    derog = any(w in low or w in text for w in pol.get("derogatory_terms", []))
    if subject and derog:
        return "flag"
    return "ok"


def gemini_policy_screen(text, pol):
    """Returns True to keep. Without a key, flagged stories are dropped (when in
    doubt, leave it out)."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return False
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    policy = "\n".join(f"- {p}" for p in pol.get("policy", []))
    prompt = ("You are the editorial gatekeeper of a news digest with this standing policy:\n"
              f"{policy}\n\nStory:\n{text}\n\n"
              "Answer ONLY with JSON {\"publish\": true} if the story complies with the policy, "
              "or {\"publish\": false} if it violates it.")
    try:
        r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=30)
        r.raise_for_status()
        ans = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        ans = re.sub(r"^```(json)?|```$", "", ans.strip(), flags=re.M).strip()
        return bool(json.loads(ans).get("publish"))
    except Exception as exc:
        log(f"policy screen error ({exc}) — leaving the story out")
        return False


def entry_date(entry):
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime.fromtimestamp(time.mktime(parsed), tz=timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)


def fetch_feed(url):
    resp = requests.get(url, headers=UA, timeout=30)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"unparseable feed ({parsed.bozo_exception})")
    return parsed.entries


def norm_title(title):
    return re.sub(r"\W+", "", title.lower())[:80]


def collect(cfg, pol):
    sections = {s: {"en": [], "ur": []} for s in SECTIONS}
    seen = set()
    dropped = 0
    army_dropped = 0
    now = datetime.now(timezone.utc)
    for feed in cfg["feeds"]:
        try:
            entries = fetch_feed(feed["url"])
        except Exception as exc:
            log(f"SKIP {feed['src']} ({feed['url']}): {exc}")
            continue
        kept = 0
        for entry in entries[:PER_FEED]:
            title = strip_html(entry.get("title", ""))
            link = entry.get("link", "")
            if not title or not link:
                continue
            key = norm_title(title)
            if key in seen:
                continue
            summary = truncate(strip_html(entry.get("summary", entry.get("description", ""))), SUMMARY_CHARS)
            date = entry_date(entry)
            if (now - date).days > 3:      # stale items out
                continue
            text = f"{title} {summary}"
            verdict = editorial_verdict(text, pol)
            if verdict == "drop" or (verdict == "flag" and not gemini_policy_screen(text, pol)):
                dropped += 1
                continue
            # Army/defence news only from the official source (ISPR)
            if feed["src"] != ISPR_SRC and "ispr.gov.pk" not in link and \
               contains_any(text, pol.get("army_subjects", [])):
                army_dropped += 1
                continue
            topic = classify_topic(text, cfg["topic_keywords"])
            pak = contains_any(text, cfg.get("pak_markers", []))
            foreign = contains_any(text, cfg.get("foreign_markers", []))
            offtopic = contains_any(text, cfg.get("offtopic_markers", []))
            if feed["section"] == "auto":
                section = classify_section(text, cfg["section_keywords"])
                if offtopic:
                    section = "world"      # showbiz/sport never lands in topical sections
                elif section == "pakistan" and not pak:
                    section = "world"      # Pakistan section only for stories ABOUT Pakistan
                elif section == "world" and topic and pak:
                    section = "pakistan"   # a hot-topic hit (bijli, pani, fuel…) in a Pakistani story
            else:
                section = feed["section"]
                if section == "pakistan" and foreign and not pak:
                    section = "world"      # foreign items inside a Pakistani outlet's feed
            if not pak:
                topic = None     # topics are for Pakistan-relevant stories, in any section
            lang = feed["lang"]
            cat = (cfg["topic_labels"].get(topic, {}) or cfg["section_labels"][section])[lang] \
                if topic else cfg["section_labels"][section][lang]
            story = {"cat": cat, "t": title, "s": summary, "src": feed["src"],
                     "url": link, "date": date.isoformat()}
            if topic:
                story["top"] = topic
            sections[section][lang].append(story)
            seen.add(key)
            kept += 1
        log(f"OK   {feed['src']} [{feed['lang']}/{feed['section']}]: kept {kept}")
    for sec in sections.values():
        for lang in ("en", "ur"):
            sec[lang].sort(key=lambda s: s["date"], reverse=True)
            # keep variety: at most 4 stories per source in a section
            per_src, pruned = {}, []
            for s in sec[lang]:
                per_src[s["src"]] = per_src.get(s["src"], 0) + 1
                if per_src[s["src"]] <= 4:
                    pruned.append(s)
            sec[lang] = pruned[:PER_SECTION]
    try:
        ispr = fetch_ispr()
        for st in ispr:
            st["cat"] = "Defence"
            sections["pakistan"]["en"].insert(0, st)
            sections["pakistan"]["ur"].insert(0, {**st, "cat": "دفاع"})
        log(f"OK   ISPR (official) [en/pakistan]: kept {len(ispr)}")
    except Exception as exc:
        log(f"SKIP ISPR ({ISPR_HOME}): {exc} — army-related items are not auto-published this run")
    if dropped:
        log(f"Editorial policy: {dropped} stories left out (agent/editorial.json).")
    if army_dropped:
        log(f"ISPR-only rule: {army_dropped} army-related stories from other outlets left out.")
    return sections


def translate_with_gemini(sections):
    """Optional: mirror top stories into the other language edition."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        log("GEMINI_API_KEY not set — each language edition uses its own feeds (no translation).")
        return sections
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    for sec_id, sec in sections.items():
        for src_lang, dst_lang, instruction in (("en", "ur", "Urdu"), ("ur", "en", "English")):
            for story in sec[src_lang][:5]:
                try:
                    prompt = (f"Translate this news headline and summary into natural journalistic {instruction}. "
                              f"Keep a respectful, factual, neutral tone consistent with the social norms of "
                              f"Pakistan and the Gulf; add nothing that is not in the source. "
                              f"Reply ONLY with JSON {{\"t\": \"...\", \"s\": \"...\"}}.\n"
                              f"Headline: {story['t']}\nSummary: {story['s']}")
                    r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]},
                                      timeout=30)
                    r.raise_for_status()
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    text = re.sub(r"^```(json)?|```$", "", text.strip(), flags=re.M).strip()
                    tr = json.loads(text)
                    mirrored = dict(story)
                    mirrored["t"], mirrored["s"] = tr["t"].strip(), tr["s"].strip()
                    mirrored["src"] = story["src"]          # credit stays with the original source
                    sec[dst_lang].append(mirrored)
                except Exception as exc:
                    log(f"translate skip ({sec_id}/{src_lang}): {exc}")
        for lang in ("en", "ur"):
            dedup, seen = [], set()
            for s in sorted(sec[lang], key=lambda s: s["date"], reverse=True):
                k = norm_title(s["t"]) or s["url"]
                if k not in seen:
                    seen.add(k)
                    dedup.append(s)
            sec[lang] = dedup[:PER_SECTION]
    return sections


def append_archive(sections):
    """Agriculture archive: every story is kept forever, never deleted."""
    try:
        with open(ARCHIVE, encoding="utf-8") as fh:
            items = json.load(fh).get("items", [])
    except Exception:
        items = []
    known = {i.get("url") for i in items}
    added = 0
    for lang in ("en", "ur"):
        for story in sections.get("agri", {}).get(lang, []):
            if story["url"] not in known:
                items.append({**story, "lang": lang})
                known.add(story["url"])
                added += 1
    items.sort(key=lambda i: i.get("date", ""), reverse=True)
    os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
    with open(ARCHIVE, "w", encoding="utf-8") as fh:
        json.dump({"updated": datetime.now(timezone.utc).isoformat(), "items": items}, fh,
                  ensure_ascii=False, indent=1)
    log(f"Archive: +{added} new, {len(items)} total (nothing deleted).")
    # General news archive (all sections): every story is kept forever
    narch = os.path.join(ROOT, "data", "archive", "news.json")
    try:
        with open(narch, encoding="utf-8") as fh:
            nitems = json.load(fh).get("items", [])
    except Exception:
        nitems = []
    nknown = {i.get("url") for i in nitems}
    nadd = 0
    for sec_id, sec in sections.items():
        for lng in ("en", "ur"):
            for story in sec.get(lng, []):
                if story.get("url") and story["url"] != "#" and story["url"] not in nknown:
                    nitems.append({**story, "sec": sec_id, "lang": lng})
                    nknown.add(story["url"])
                    nadd += 1
    nitems.sort(key=lambda i: i.get("date", ""), reverse=True)
    with open(narch, "w", encoding="utf-8") as fh:
        json.dump({"updated": datetime.now(timezone.utc).isoformat(), "items": nitems}, fh,
                  ensure_ascii=False, indent=1)
    log(f"News archive: +{nadd} new, {len(nitems)} total (nothing deleted).")


def main():
    with open(CONFIG, encoding="utf-8") as fh:
        cfg = json.load(fh)
    pol = load_editorial()
    sections = collect(cfg, pol)
    total = sum(len(sec[lang]) for sec in sections.values() for lang in ("en", "ur"))
    if total == 0:
        log("No stories fetched — keeping the previous data/news.json untouched.")
        sys.exit(0)
    sections = translate_with_gemini(sections)
    append_archive(sections)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    payload = {"updated": datetime.now(timezone.utc).isoformat(), "sections": sections}
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    log(f"Wrote {OUT} with {total} stories.")


if __name__ == "__main__":
    main()
