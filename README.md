# Aam Awam — عام عوام

Bilingual (Urdu / English) automated news digest for **aamawam.com**.
An agent refreshes the site every hour from credited publications; every story
names its source, links to it, and is shown **as published**. Runs entirely on
free services: GitHub Actions (the agent) + GitHub Pages (the hosting).

## How it works

```
RSS feeds (Dawn, BBC, Tribune, Geo, BBC Urdu, …)      Stooq quotes      Open-Meteo
          │                                                │                │
          ▼                                                ▼                ▼
agent/update_news.py                          agent/update_rates.py   agent/update_weather.py
          │                                                │                │
          └────────────► data/*.json  ◄────────────────────┴────────────────┘
                              │
                 index.html reads these files
                 (falls back to built-in samples if absent)
```

- `.github/workflows/update.yml` runs the three scripts **every hour** and commits
  the refreshed `data/` files; GitHub Pages redeploys automatically.
- No API keys are required. Optionally add a `GEMINI_API_KEY` repository secret
  (free tier at aistudio.google.com) and the agent will also translate top
  stories so both language editions carry the same news.

## Site structure (10 tabs)

International (top ~20 world channels) · Pakistan (hot-topics filter + rates
board) · Business (rates board) · **Agriculture** (crops/rain/drought/pesticide
news + government circulars + a permanent searchable archive) · Science & Tech ·
**Kids' World** (learn & explore, books, exams & admissions incl. ICAP/ICMAP,
competitions, student news) · **Tourism** (destinations, best time, weather,
visa basics) · Weather · **Editorial & Letters** (reader submissions, published
after your approval) · DIY.

## Owner-only controls (the agent never writes to `data/manual/`)

- **Ads & third-party links:** only `data/manual/ads.json` — edited by hand or
  **from Telegram** (commands accepted from your TELEGRAM_OWNER_CHAT_ID only).
  Send the bot pictures/a video with a caption:

  ```
  /ad way-paints
  from: 2026-12-27
  to: 2027-01-10
  hours: 8-22
  seconds: 5
  title: WAY Paints — every colour with us
  title_ur: وے پینٹس — ہر رنگ ہمارے سنگ
  text: Contact: 0300-6069091
  text_ur: رابطہ: 0300-6069091
  ```

  Media is auto-fitted to the standard 900×500 banner (videos ≤30s, muted,
  looping). `/ad stop <name>` stops an ad; `/ad list` shows all slots. The
  command is picked up on the hourly run; display itself starts and stops
  exactly on the from/to dates and daily hour window (Pakistan time), and an
  expired ad stays stored but hidden until you reset it with new dates. The
  site has no posting/comment feature of any kind — only you can place ads.
- **Editorials & letters:** `data/manual/editorials.json`. Readers submit via
  the Telegram bot (below); you review, then paste approved pieces here with
  the writer's name, city and date — adding the entry *is* the approval.
- **Agriculture circulars:** `data/manual/circulars.json` — federal/provincial
  notifications with official links (gov sites rarely offer RSS).
- **Kids' events:** `data/manual/kids-events.json` — exam/admission dates and
  competitions, updated from board/HEC/ICAP/ICMAP announcements.
- **Grocery & fuel rates:** `data/manual/grocery.json` (no reliable free API
  exists for Pakistani retail prices — update after PBS SPI bulletins or OGRA
  announcements). Gold, silver and the dollar are fetched automatically.
- **News sources:** `agent/feeds.json` — add/remove feeds, tune the hot-topic
  keywords. A feed that fails is skipped and noted in the Actions log.

## Telegram bot — @aam_awam_bot (submissions inbox)

Readers message **t.me/aam_awam_bot** for feedback, ad quotation requests,
editorials and letters, beginning the message with one word: *Feedback*, *Ad*,
*Editorial* or *Letter* (or فیڈبیک / اشتہار / اداریہ / مراسلہ). Every hour the
agent forwards each submission to **your** private Telegram chat and sends the
writer a bilingual confirmation. Submissions never enter the public repository.

One-time setup:

1. You already created the bot in **@BotFather**. There, copy its **token**
   (keep it secret) and add it as a repository secret:
   Settings → Secrets and variables → Actions → New secret →
   name `TELEGRAM_BOT_TOKEN`, value = the token.
2. Send any message to your bot from your own Telegram, then run the workflow
   once (Actions → Hourly site update → Run workflow). The log will print
   *"TELEGRAM_OWNER_CHAT_ID not set … chat id NNNN"* — add that number as a
   second secret named `TELEGRAM_OWNER_CHAT_ID`. From then on all submissions
   land in your chat.
3. Optional, in @BotFather → Edit Bot → Edit Description, paste:
   *"پیغام کے شروع میں لکھیے: فیڈبیک، اشتہار، اداریہ یا مراسلہ — پھر اپنا نام،
   شہر اور بات۔ / Begin your message with: Feedback, Ad, Editorial or Letter —
   then your name, city and your text."*

Replies are sent when the hourly agent runs, so confirmations arrive within
the hour. (Instant replies are possible later with a free Cloudflare Worker —
the site needs no change for that.)

## The permanent agriculture archive

`data/archive/agri.json` — every agriculture story the agent collects is
appended here and **never deleted**; the Agriculture tab searches it by keyword
and date range. If the file grows very large after a few years, split it by
year (the site reads whatever the file contains).

## Deploy (one time, ~15 minutes, free)

1. **Create the repository.** Sign in at github.com → New repository →
   name `aamawam`, **Public** (public repos get unlimited free Actions minutes)
   → upload all files in this folder (keep the folder structure).
2. **Enable Pages.** Repo → Settings → Pages → Source: *Deploy from a branch* →
   Branch `main`, folder `/ (root)` → Save.
3. **Run the agent once.** Repo → Actions → enable workflows → *Hourly site
   update* → Run workflow. From then on it runs itself every hour.
4. **Connect the domain (Namecheap).** Domain List → aamawam.com → Advanced DNS:
   | Type | Host | Value |
   |------|------|-------|
   | A | @ | 185.199.108.153 |
   | A | @ | 185.199.109.153 |
   | A | @ | 185.199.110.153 |
   | A | @ | 185.199.111.153 |
   | CNAME | www | `<your-github-username>.github.io.` |

   Remove any parking A/URL-redirect records. Then repo → Settings → Pages →
   Custom domain: `www.aamawam.com` → Save → tick **Enforce HTTPS** once the
   check passes (DNS can take up to an hour).

## Notes

- The agent publishes **headlines + short summaries + source link** only — it
  does not copy full articles. Keep it that way: it is what makes the
  "Source: … — as published" model fair to the original publishers.
- Weather: Open-Meteo, free for non-commercial use, no key.
- Gold/silver/dollar: Stooq free delayed market quotes, converted to PKR per
  tola (1 tola = 11.6638 g). Figures are indicative market rates, not a dealer
  quote; the site labels them with their source.
