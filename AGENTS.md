# AGENTS.md — Operational Contract for Corvus 🐦‍⬛

**Corvus** is a lean, £0/mo Python radar for free PC games, UK deals, and standout open-source AI repositories.

## Core Invariants
1. **Zero Black Boxes (Learning-First):** Keep code small, clear, and readable. Build in tiny steps and explain key Python concepts interactively rather than dumping large abstractions.
2. **Dependency Minimalism:** Prefer Python's standard library (`urllib.request`, `json`, `xml.etree.ElementTree`, `pathlib`) before adding third-party packages.
3. **Alert-Only, Zero Brittle Scrapers:** Use public JSON/RSS feeds only—no CAPTCHA-bypassing or stealth browser automation.
4. **Zero Secrets in Git:** Keep any future notification tokens/webhooks in `.env` (gitignored) or GitHub Secrets.

## Session Close-Out Protocol (Handoff to Syl)
When Andrei says **"close out the session"** (or similar wrap-up cue):
1. Update `PROJECT_STATUS.md` (keep ≤20 lines: current stage/version, last shipped, active blockers, next smallest action, and `Last Updated` date)—this serves as the live dispatch read by Syl (`../Syl`).
2. Verify `uv run python corvus.py` runs cleanly, then stage, commit (Conventional Commit), and push changes to GitHub.
3. Output a short, scannable **Session Summary** (what shipped, commit hash/push status, and next smallest action).
