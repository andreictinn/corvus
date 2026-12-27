# Project Status — Corvus 🐦‍⬛ (Freebies & Opportunity Radar)

> Concise cross-repo dispatch for Syl (keep ≤20 lines; update at end of coding sessions).

- **Stage:** Live / Automated (`v0.5` — Hardened radar, structured logging, CI cron, `ntfy.sh` push & optional Gemini fine-print check)
- **Operating Cost:** £0.00/month (100% Python stdlib + GitHub Actions twice-weekly cron + `ntfy.sh` + free-tier `gemini-3.5-flash-lite`)
- **Stack:** Python 3 stdlib (`urllib.request`, `json`, `xml.etree.ElementTree`, `re`, `logging`, `argparse`, `unittest`) + `config.json` + `.github/workflows/corvus.yml`
- **Last Shipped:**
  - `v0.5.1`: Added permanent deduplicated finds archive (`archive.json` + categorized `archive.md` with discovery dates, `--repos` CLI view, and GitHub Actions auto-commit), on top of `v0.5` (7 bug fixes, rotating `logs/corvus.log` + `logs/runs.jsonl`, `--dry-run`/`--stats`, category-scoped rules, prize-draw cap, retry backoff, `.env` loader, `ntfy.sh` push, `gemini-3.5-flash-lite` fine-print check, CI cron, and 14 stdlib unit tests).
- **Active Blockers:** None.
- **Next Smallest Action:** Browse `archive.md` on GitHub as weekly runs populate it, and add Telegram support later when ready.
- **Last Updated:** 2026-12-27
