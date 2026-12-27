# Corvus 🐦‍⬛

> A lean, £0/mo Python radar for free PC games, UK trials/freebies/prize draws, and standout open-source AI repos—with a deterministic Find Evaluator and zero CAPTCHA scrapers.

## Features (v0.3)
- **Declarative Config (`config.json`):** Tune RSS feeds, gambling blocklist, prize-draw signals, personal watchlist, and scoring weights without editing Python code.
- **Zero External Dependencies:** Pure Python 3 standard library (`urllib.request`, `json`, `xml.etree.ElementTree`, `re`, `pathlib`).
- **Smart Deduplication:** Strips `?utm_*` tracking parameters, deduplicates cross-source PC games (Epic vs. GamerPower), and prunes `seen.json` automatically after 90 days.
- **Transparent Find Evaluator:** Blocks gambling, flags `🎟️ Prize Draw` competitions, promotes `🎯 Watchlist Hit` matches, parses RSS `<description>` summaries, and surfaces `⏰ Ends` deadlines.

## Quickstart
```powershell
uv run python corvus.py
# Force a fresh run ignoring seen.json:
uv run python corvus.py --reset
```

Outputs a clean Markdown digest to `latest_digest.md`.
