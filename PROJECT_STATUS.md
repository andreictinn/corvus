# Project Status — Corvus 🐦‍⬛ (Freebies & Opportunity Radar)

> Concise cross-repo dispatch for Syl (keep ≤20 lines; update at end of coding sessions).

- **Stage:** Live / Iterating (`v0.3` — Config-driven multi-source radar + Find Evaluator)
- **Operating Cost:** £0.00/month (zero-dependency Python stdlib → GitHub Actions weekly cron next)
- **Stack:** Python 3 stdlib (`urllib.request`, `json`, `xml.etree.ElementTree`, `re`, `pathlib`) + `config.json`
- **Last Shipped:**
  - `v0.3`: Extracted declarative `config.json`, added RSS `<description>` parsing, `?utm_*` URL normalization, cross-source game title dedupe, `⏰ Ends` deadlines, 90-day `seen.json` pruning, `🎟️ Prize Draw` & `🎯 Watchlist Hit` badges, and pushed initial repo to GitHub.
- **Active Blockers:** None.
- **Next Smallest Action:** Add 15-line GitHub Actions weekly cron + `ntfy.sh` / Telegram push ping (v0.4), then optional Gemini Flash fine-print checker.
- **Last Updated:** 2026-12-27
