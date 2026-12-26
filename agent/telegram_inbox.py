#!/usr/bin/env python3
"""Aam Awam Telegram inbox (@aam_awam_bot).

Readers message the bot with feedback, ad quotation requests, editorials or
letters. Each run this script:
  1. collects new messages (getUpdates),
  2. forwards each one to the owner's private Telegram chat, labelled by kind,
  3. sends the writer a bilingual confirmation.

Submissions are NEVER written into the public repository — they go only to the
owner's chat. Only the last processed update id is stored (data/tg_state.json).

Secrets (GitHub repo -> Settings -> Secrets -> Actions):
  TELEGRAM_BOT_TOKEN       from @BotFather
  TELEGRAM_OWNER_CHAT_ID   your own chat id (message the bot, then this script's
                           first run prints it in the Actions log if unset)
"""
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "data", "tg_state.json")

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


def log(msg):
    print(f"[telegram] {msg}", flush=True)


def kind_of(text):
    head = (text or "").strip().lstrip("/#*«\"'").lower()[:40]
    for kind, words in KINDS:
        if any(head.startswith(w) for w in words):
            return kind
    return "message"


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

    handled = 0
    for upd in updates:
        offset = max(offset, upd["update_id"] + 1)
        msg = upd.get("message") or upd.get("edited_message")
        if not msg:
            continue
        chat_id = msg["chat"]["id"]
        frm = msg.get("from", {})
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or "—"
        uname = f"@{frm['username']}" if frm.get("username") else "no username"
        text = msg.get("text") or msg.get("caption") or ""
        if text.strip() == "/start":
            try:
                requests.post(f"{api}/sendMessage", json={"chat_id": chat_id, "text":
                    "عام عوام میں خوش آمدید! پیغام کے شروع میں لکھیے: «فیڈبیک»، «اشتہار»، «اداریہ» یا «مراسلہ» — پھر اپنا نام، شہر اور بات۔\n\n"
                    "Welcome to Aam Awam! Begin your message with: \"Feedback\", \"Ad\", \"Editorial\" or \"Letter\" — then your name, city and your text."},
                    timeout=20)
            except Exception as exc:
                log(f"welcome reply failed: {exc}")
            continue
        if not text.strip():
            continue
        kind = kind_of(text)
        if owner:
            try:
                head = f"{LABELS[kind]}\nFrom: {name} ({uname}, id {frm.get('id')})\n{'—' * 20}\n"
                requests.post(f"{api}/sendMessage",
                              json={"chat_id": owner, "text": (head + text)[:4000]}, timeout=20)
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

    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump({"offset": offset}, fh)
    log(f"Handled {handled} submission(s); offset now {offset}.")


if __name__ == "__main__":
    main()
