# Project Status — Corvus 🐦‍⬛ (Freebies & Opportunity Radar)

> Concise cross-repo dispatch for Syl (keep ≤20 lines; update at end of coding sessions).

- **Stage:** Live / Automated (`v0.5` — Hardened radar, structured logging, CI cron, `ntfy.sh` push & optional Gemini fine-print check)
- **Operating Cost:** £0.00/month (100% Python stdlib + GitHub Actions twice-weekly cron + `ntfy.sh` + free-tier `gemini-3.5-flash-lite`)
- **Stack:** Python 3 stdlib (`urllib.request`, `json`, `xml.etree.ElementTree`, `re`, `logging`, `argparse`, `unittest`) + `config.json` + `.github/workflows/corvus.yml`
- **Last Shipped:**
  - `v0.5`: Fixed 7 smoke-test bugs (`100%` regex boundary, overflow drip, cross-run game dedupe, hyphenated title collisions, Epic `null` fields, Atom `<link>`/`<content>`, over-broad filters); added rotating `logs/corvus.log` + `logs/runs.jsonl`, `--dry-run`/`--stats`, category-scoped rules, prize-draw score cap, retry backoff, `.env` loader, `ntfy.sh` push, `gemini-3.5-flash-lite` fine-print check, GitHub Actions workflow + secrets, and 13 stdlib unit tests.
- **Active Blockers:** None.
- **Next Smallest Action:** Trigger a manual run of `Corvus Radar` in GitHub Actions to verify cloud push alerts & artifact uploads, then consider Telegram support later.
- **Last Updated:** 2026-12-27
