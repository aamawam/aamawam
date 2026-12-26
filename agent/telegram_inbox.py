#!/usr/bin/env python3
"""Aam Awam Telegram inbox and ad manager (@aam_awam_bot).

PUBLIC readers message the bot with feedback, ad quotation requests, editorials
or letters: each is forwarded to the owner's private chat and the writer gets a
bilingual confirmation. Submissions are never written into the public repo.

The OWNER (messages from TELEGRAM_OWNER_CHAT_ID only) also manages the site's
ad slots from Telegram:

  /ad list                         -> current slots and schedules
  /ad stop <slug>                  -> stop displaying that ad now
  /ad <slug>                       -> create/replace an ad; attach 1+ photos or
      from: 2026-12-27                a video (album captions count). Media is
      to: 2027-01-10                  auto-fitted to the standard 900x500 banner
      hours: 8-22                     (videos: max 30s, muted). Display runs
      seconds: 5                      only inside from/to dates and the daily
      title: WAY Paints               hour window (Pakistan time) and stops by
      title_ur: ...                   itself when expired, until reset.
      text: ... / text_ur: ...

Commands are read on the hourly run; the schedule itself is enforced by the
site every minute, so start/stop is exact.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "data", "tg_state.json")
ADS_JSON = os.path.join(ROOT, "data", "manual", "ads.json")
ADS_DIR = os.path.join(ROOT, "data", "manual", "ads")
BANNER_W, BANNER_H, VIDEO_MAX_S = 900, 500, 30

KINDS = [
    ("ad",        ["ad", "ads", "advert", "quotation", "اشتہار", "نرخ"]),
    ("editorial", ["editorial", "اداریہ", "idaria"]),
    ("letter",    ["letter", "مراسلہ", "خط", "murasala"]),
    ("feedback",  ["feedback", "فیڈبیک", "رائے", "تجویز"]),
]
LABELS = {"ad": "📢 AD QUOTATION REQUEST", "editorial": "📝 EDITORIAL SUBMISSION",
          "letter": "✉️ LETTER TO THE EDITOR", "feedback": "💬 FEEDBACK",
          "message": "📨 MESSAGE"}
CONFIRM = ("شکریہ! آپ کا پیغام عام عوام ڈیسک کو موصول ہو گیا ہے۔ "
           "اداریہ یا مراسلہ منظوری کے بعد آپ کے نام اور تاریخ کے ساتھ شائع ہوگا۔\n\n"
           "Thank you! Your message has reached the Aam Awam desk. "
           "An editorial or letter, once approved, is published with your name and date.")
WELCOME = ("عام عوام میں خوش آمدید! پیغام کے شروع میں لکھیے: «فیڈبیک»، «اشتہار»، «اداریہ» یا «مراسلہ» — پھر اپنا نام، شہر اور بات۔\n\n"
           "Welcome to Aam Awam! Begin your message with: \"Feedback\", \"Ad\", \"Editorial\" or \"Letter\" — then your name, city and your text.")


def log(msg):
    print(f"[telegram] {msg}", flush=True)


def kind_of(text):
    head = (text or "").strip().lstrip("/#*«\"'").lower()[:40]
    for kind, words in KINDS:
        if any(head.startswith(w) for w in words):
            return kind
    return "message"


# ---------- owner ad commands ----------

def norm_slug(word):
    return re.sub(r"[^a-z0-9-]", "-", (word or "").lower())[:40] or None


def parse_ad_command(text):
    """First line '/ad <name>', '/ad list', '/stopad <name>' (or '/ad stop <name>');
    later lines 'key: value'. Also on one line separated by commas. Keys accepted:
    from, to, hours (6-18), hours from / hours to (06:00), seconds / display per round,
    title, title_ur, text, text_ur."""
    raw = (text or "").strip()
    if not raw.lower().startswith(("/ad", "/stopad", "/listad")):
        return None
    parts = re.split(r"[\n,]+", raw)
    lines = [l.strip().strip("`'\"") for l in parts if l.strip().strip("`'\"")]
    head = lines[0].split()
    first = head[0].lower()
    if first == "/stopad":
        return {"action": "stop", "slug": norm_slug(head[1]) if len(head) > 1 else None}
    if first == "/listad" or (len(head) > 1 and head[1].lower() == "list"):
        return {"action": "list"}
    if len(head) > 1 and head[1].lower() == "stop":
        return {"action": "stop", "slug": norm_slug(head[2]) if len(head) > 2 else None}
    cmd = {"action": "set", "slug": norm_slug(head[1]) if len(head) > 1 else None, "fields": {}}
    for line in lines[1:]:
        m = re.match(r"([a-z_ ]+?)\s*[:=]\s*(.+)", line, re.I)
        if m:
            key = re.sub(r"\s+", "_", m.group(1).strip().lower())
            cmd["fields"][key] = m.group(2).strip()
    f = cmd["fields"]
    if "display_per_round" in f:                      # 'display per round: 5 sec'
        f.setdefault("seconds", f["display_per_round"])
    if "hours_from" in f or "hours_to" in f:          # 'hours from: 06:00' / 'hours to: 18:00'
        f.setdefault("hours", f"{f.get('hours_from', '0:00')}-{f.get('hours_to', '24:00')}")
    return cmd


def load_ads():
    try:
        with open(ADS_JSON, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {"slots": []}


def save_ads(data):
    os.makedirs(os.path.dirname(ADS_JSON), exist_ok=True)
    with open(ADS_JSON, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)


def to_banner_image(src, dst):
    from PIL import Image
    im = Image.open(src).convert("RGB")
    im.thumbnail((BANNER_W, BANNER_H))
    canvas = Image.new("RGB", (BANNER_W, BANNER_H), (255, 255, 255))
    canvas.paste(im, ((BANNER_W - im.width) // 2, (BANNER_H - im.height) // 2))
    canvas.save(dst, quality=85)


def to_banner_video(src, dst):
    vf = (f"scale={BANNER_W}:{BANNER_H}:force_original_aspect_ratio=decrease,"
          f"pad={BANNER_W}:{BANNER_H}:(ow-iw)/2:(oh-ih)/2:white")
    subprocess.run(["ffmpeg", "-y", "-i", src, "-t", str(VIDEO_MAX_S), "-vf", vf,
                    "-an", "-movflags", "+faststart", dst],
                   check=True, capture_output=True, timeout=300)


def download_tg_file(api, token, file_id, dst):
    r = requests.get(f"{api}/getFile", params={"file_id": file_id}, timeout=30)
    r.raise_for_status()
    path = r.json()["result"]["file_path"]
    with requests.get(f"https://api.telegram.org/file/bot{token}/{path}", timeout=120, stream=True) as resp:
        resp.raise_for_status()
        with open(dst, "wb") as fh:
            for chunk in resp.iter_content(1 << 16):
                fh.write(chunk)


def describe_slot(s):
    sc = s.get("schedule") or {}
    return (f"• {s.get('slug','?')}: {len(s.get('images',[]))} media, "
            f"{s.get('seconds',5)}s/slide, {sc.get('from','…')} → {sc.get('to','…')}, "
            f"hours {sc.get('hours','0-24')} PKT")


def handle_owner_ads(api, token, owner, owner_msgs):
    """owner_msgs: this run's messages from the owner's chat. Messages are grouped
    in order: each /ad command starts a group and takes the media that follows it
    (or the media sent just before it, for albums sent first). Several commands in
    one batch are handled separately. Returns reply text or None."""
    groups, cur = [], None
    for msg in owner_msgs:
        text = msg.get("text") or msg.get("caption") or ""
        parsed = parse_ad_command(text)
        if parsed:
            cur = {"cmd": parsed, "media": []}
            groups.append(cur)
        if cur is None and (msg.get("photo") or msg.get("video") or msg.get("animation")):
            cur = {"cmd": None, "media": []}
            groups.append(cur)
        if msg.get("photo"):
            cur["media"].append(("photo", msg["photo"][-1]["file_id"]))
        for key in ("video", "animation"):
            if msg.get(key):
                cur["media"].append(("video", msg[key]["file_id"]))
    merged = []
    for g in groups:
        if merged and merged[-1]["cmd"] is None and g["cmd"] and not g["media"]:
            g["media"] = merged.pop()["media"]
        merged.append(g)
    replies = []
    for g in merged:
        if g["cmd"] is None:
            continue
        reply = apply_owner_ad(api, token, g["cmd"], g["media"])
        if reply:
            replies.append(reply)
    return "\n\n".join(replies) if replies else None


def apply_owner_ad(api, token, cmd, media):
    ads = load_ads()
    if cmd["action"] == "list":
        slots = ads.get("slots", [])
        return "Ad slots:\n" + ("\n".join(describe_slot(s) for s in slots) if slots else "(none)")
    if cmd["action"] == "stop":
        for s in ads.get("slots", []):
            if s.get("slug") == cmd["slug"]:
                s.setdefault("schedule", {})["to"] = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
                save_ads(ads)
                return f"Stopped '{cmd['slug']}'. It no longer displays; send /ad {cmd['slug']} with new dates to reset."
        return f"No slot named '{cmd['slug']}'. Send /ad list to see slots."
    if not cmd["slug"]:
        return "Give the ad a name: /ad <name>, e.g. /ad way-paints"
    f = cmd["fields"]
    os.makedirs(ADS_DIR, exist_ok=True)
    files = []
    for i, (mtype, file_id) in enumerate(media[:10], 1):
        try:
            raw = os.path.join(ADS_DIR, f"_raw_{i}")
            download_tg_file(api, token, file_id, raw)
            if mtype == "photo":
                out = f"{cmd['slug']}-{i}.jpg"
                to_banner_image(raw, os.path.join(ADS_DIR, out))
            else:
                out = f"{cmd['slug']}-{i}.mp4"
                to_banner_video(raw, os.path.join(ADS_DIR, out))
            os.remove(raw)
            files.append(f"data/manual/ads/{out}")
        except Exception as exc:
            log(f"media {i} failed: {exc}")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slot = next((s for s in ads.get("slots", []) if s.get("slug") == cmd["slug"]), None)
    if not slot:
        slot = {"slug": cmd["slug"], "url": "#"}
        ads.setdefault("slots", []).insert(0, slot)
    title = f.get("title") or (slot.get("t") or {}).get("en") or cmd["slug"].replace("-", " ").title()
    slot["t"] = {"en": title, "ur": f.get("title_ur") or (slot.get("t") or {}).get("ur") or title}
    text_en = f.get("text") or (slot.get("s") or {}).get("en") or ""
    slot["s"] = {"en": text_en, "ur": f.get("text_ur") or (slot.get("s") or {}).get("ur") or text_en}
    if files:
        slot["images"] = files
    sec = re.search(r"\d+", str(f.get("seconds", slot.get("seconds", 5))))
    slot["seconds"] = max(2, min(60, int(sec.group()))) if sec else 5
    old = slot.get("schedule") or {}
    hours = str(f.get("hours", old.get("hours", "0-24")))
    if not re.match(r"^\d{1,2}(:\d{2})?\s*-\s*\d{1,2}(:\d{2})?$", hours):
        hours = "0-24"
    slot["schedule"] = {"from": f.get("from", old.get("from", today)),
                        "to": f.get("to", old.get("to", today)),
                        "hours": hours}
    # updated slot goes first so it takes the display slot while active
    ads["slots"] = [slot] + [s for s in ads["slots"] if s is not slot]
    save_ads(ads)
    return (f"Ad '{cmd['slug']}' saved ✔\n{len(files) or len(slot.get('images', []))} media (banner {BANNER_W}×{BANNER_H}), "
            f"{slot['seconds']}s per slide\nDisplays {slot['schedule']['from']} → {slot['schedule']['to']}, "
            f"hours {slot['schedule']['hours']} (Pakistan time), then stops by itself.\n"
            f"It goes live when this run's data deploys (a few minutes).")


# ---------- main ----------

def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    owner = os.environ.get("TELEGRAM_OWNER_CHAT_ID", "").strip()
    if not token:
        log("TELEGRAM_BOT_TOKEN not set — skipping inbox run.")
        return
    api = f"https://api.telegram.org/bot{token}"

    try:
        with open(STATE, encoding="utf-8") as fh:
            offset = json.load(fh).get("offset", 0)
    except Exception:
        offset = 0
    try:
        r = requests.get(f"{api}/getUpdates", params={"offset": offset, "timeout": 0}, timeout=30)
        r.raise_for_status()
        updates = r.json().get("result", [])
    except Exception as exc:
        log(f"getUpdates failed ({exc}); will retry next hour.")
        sys.exit(0)

    handled, owner_msgs = 0, []
    for upd in updates:
        offset = max(offset, upd["update_id"] + 1)
        msg = upd.get("message") or upd.get("edited_message")
        if not msg:
            continue
        chat_id = msg["chat"]["id"]
        frm = msg.get("from", {})
        text = msg.get("text") or msg.get("caption") or ""
        if owner and str(chat_id) == owner:
            if text.lower().lstrip().startswith("/ad") or msg.get("photo") or msg.get("video") or msg.get("animation"):
                owner_msgs.append(msg)
                continue
        if text.strip() == "/start":
            try:
                requests.post(f"{api}/sendMessage", json={"chat_id": chat_id, "text": WELCOME}, timeout=20)
            except Exception as exc:
                log(f"welcome reply failed: {exc}")
            continue
        if not text.strip():
            continue
        kind = kind_of(text)
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or "—"
        uname = f"@{frm['username']}" if frm.get("username") else "no username"
        if owner:
            try:
                head = f"{LABELS[kind]}\nFrom: {name} ({uname}, id {frm.get('id')})\n{'—' * 20}\n"
                requests.post(f"{api}/sendMessage", json={"chat_id": owner, "text": (head + text)[:4000]}, timeout=20)
            except Exception as exc:
                log(f"forward to owner failed: {exc}")
        else:
            log(f"TELEGRAM_OWNER_CHAT_ID not set. A '{kind}' arrived from chat id {chat_id} — "
                f"set that id as the secret if this is you.")
        try:
            requests.post(f"{api}/sendMessage", json={"chat_id": chat_id, "text": CONFIRM}, timeout=20)
        except Exception as exc:
            log(f"confirmation failed: {exc}")
        handled += 1

    if owner_msgs:
        try:
            reply = handle_owner_ads(api, token, owner, owner_msgs)
        except Exception as exc:
            reply = f"Ad command failed: {exc}"
            log(reply)
        if reply:
            try:
                requests.post(f"{api}/sendMessage", json={"chat_id": owner, "text": reply[:4000]}, timeout=20)
            except Exception as exc:
                log(f"owner reply failed: {exc}")

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump({"offset": offset}, fh)
    log(f"Handled {handled} submission(s), {len(owner_msgs)} owner ad message(s); offset now {offset}.")


if __name__ == "__main__":
    main()
