# Corvus 🐦‍⬛

> A lean, £0/mo Python radar for free PC games, UK trials/freebies/prize draws, and standout open-source AI repos—with a deterministic Find Evaluator, structured run logging, optional push alerts, and zero external dependencies.

## Features (v0.5)
- **Zero External Dependencies:** 100% Python 3 standard library (`urllib.request`, `json`, `xml.etree.ElementTree`, `re`, `logging`, `argparse`, `pathlib`).
- **Declarative, Category-Scoped Config (`config.json`):** Tune RSS feeds (`deals` / `tech`), gambling blocklist, prize-draw signals, personal watchlist, and scoring weights without editing Python code.
- **Smart Deduplication & Resilience:** Strips `?utm_*` params, deduplicates cross-source PC games across runs (preserving hyphenated titles like *Spider-Man 2*), retries transient HTTP `429`/`5xx` errors once, and prunes `seen.json` after 90 days.
- **Transparent Find Evaluator:** Blocks gambling on deals/games, caps `🎟️ Prize Draw` scores below guaranteed windfalls, promotes `🎯 Watchlist Hit` matches, and surfaces `⏰ Ends` deadlines.
- **Run Observability (`logs/`):** Rotating UTF-8 debug log (`logs/corvus.log`) + structured per-run ledger (`logs/runs.jsonl`) viewable with `--stats`.
- **Permanent Finds Archive (`archive.md` & `archive.json`):** Deduplicated, categorized historical log of every repo, game, and deal Corvus finds (with original discovery dates, auto-committed by GitHub Actions, and browseable via `--repos`).
- **Automated Cron & £0 Push Alerts (`.github/workflows/corvus.yml`):** Twice-weekly GitHub Actions schedule with `actions/cache` for `seen.json`, `ntfy.sh` push alerts for `🔥 Top Windfall` / `🎯 Watchlist Hit` finds (`CORVUS_NTFY_TOPIC`), and optional £0-tier `gemini-3.5-flash-lite` fine-print checks on top UK deals (`GEMINI_API_KEY`).

## Quickstart
```powershell
# Normal run (updates latest_digest.md, seen.json, and logs/):
uv run python corvus.py

# Preview without modifying seen.json, digest, or ledger:
uv run python corvus.py --dry-run

# Force a fresh run ignoring seen.json:
uv run python corvus.py --reset

# Inspect health of the last 7 runs:
uv run python corvus.py --stats

# Browse archived AI & tech repos newest-first:
uv run python corvus.py --repos

# Run the stdlib test suite:
uv run python -m unittest -v
```

## Optional Secrets (Local `.env` or GitHub Actions Secrets)
- `CORVUS_NTFY_TOPIC`: Private topic name on [ntfy.sh](https://ntfy.sh) for push notifications on top finds.
- `GEMINI_API_KEY`: Free-tier Google AI Studio key to enable `🔍` fine-print checks on high-scoring UK deals (`score >= 4`).
