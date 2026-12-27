"""Corvus v0.5 — Lean Python radar for free PC games, UK windfalls & open-source AI."""

import argparse
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE_DIR = Path(__file__).parent
ENV_FILE = BASE_DIR / ".env"
CONFIG_FILE = BASE_DIR / "config.json"
SEEN_FILE = BASE_DIR / "seen.json"
DIGEST_FILE = BASE_DIR / "latest_digest.md"
ARCHIVE_JSON_FILE = BASE_DIR / "archive.json"
ARCHIVE_MD_FILE = BASE_DIR / "archive.md"
LOGS_DIR = BASE_DIR / "logs"
LOG_FILE = LOGS_DIR / "corvus.log"
RUNS_LEDGER_FILE = LOGS_DIR / "runs.jsonl"

EPIC_URL = (
    "https://store-site-backend-static.ak.epicgames.com/"
    "freeGamesPromotions?locale=en-GB&country=GB&allowCountries=GB"
)
GAMERPOWER_URL = "https://www.gamerpower.com/api/giveaways?platform=pc&type=game"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CorvusRadar/0.5)"}
GEMINI_INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1/interactions"
GEMINI_FINE_PRINT_MODEL = "gemini-3.5-flash-lite"
ALERT_BADGES = {"🔥 Top Windfall", "🎯 Watchlist Hit"}

logger = logging.getLogger("corvus")


def setup_logging(log_file: Path | None = None) -> logging.Logger:
    """Configure a rotating UTF-8 file logger for run investigation and bug tracking."""
    target = log_file or LOG_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    resolved = str(target.resolve())
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler) and handler.baseFilename == resolved:
            return logger
        logger.removeHandler(handler)
        handler.close()

    handler = RotatingFileHandler(target, maxBytes=512_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-5s | %(message)s", "%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    return logger


def append_run_record(record: dict, ledger_file: Path | None = None) -> None:
    """Append a single structured JSON summary line for each radar run."""
    target = ledger_file or RUNS_LEDGER_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_dotenv(env_file: Path | None = None) -> None:
    """Load KEY=VALUE pairs from local .env into os.environ without overriding existing vars."""
    target = env_file or ENV_FILE
    if not target.exists():
        return
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config() -> dict:
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def fetch_text(url: str, retries: int = 1, backoff_sec: float = 2.0) -> str:
    """Fetch a URL as UTF-8 text, retrying once on transient network/5xx/429 errors."""
    req = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            transient = err.code == 429 or err.code >= 500
            if not transient or attempt == retries:
                raise
            logger.warning("Transient HTTP %d for %s; retrying in %.1fs", err.code, url, backoff_sec)
            time.sleep(backoff_sec)
        except (urllib.error.URLError, TimeoutError) as err:
            if attempt == retries:
                raise
            logger.warning("Transient network error for %s (%s); retrying in %.1fs", url, err, backoff_sec)
            time.sleep(backoff_sec)
    raise RuntimeError(f"Unreachable retry loop exit for {url}")


def clean_url(url: str) -> str:
    """Strip utm_* tracking parameters so duplicate links normalize cleanly."""
    parsed = urllib.parse.urlsplit(url.strip())
    params = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    ]
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(params)))


def clean_title(raw: str) -> str:
    """Unescape HTML entities and collapse whitespace so Markdown links stay intact."""
    text = re.sub(r"\s+", " ", html.unescape(raw or "")).strip()
    return text or "Untitled"


def strip_html(raw: str, max_len: int = 180) -> str:
    """Convert raw RSS HTML descriptions into concise plain text."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return (text[: max_len - 1] + "…") if len(text) > max_len else text


def normalize_title_key(title: str) -> str:
    """Normalize a game title to catch cross-source duplicates without splitting hyphenated names."""
    base = re.split(r"\(|—|\s+-\s+|giveaway", title.lower(), maxsplit=1)[0]
    return re.sub(r"[^a-z0-9]+", "", base)


def matches_term(term: str, text: str) -> bool:
    """Match a keyword or phrase with token boundaries that work even for symbols like '100%'."""
    return bool(re.search(rf"(?<!\w){re.escape(term.lower())}(?!\w)", text))


def fetch_epic_free_games() -> list[dict[str, str]]:
    payload = json.loads(fetch_text(EPIC_URL))
    elements = (
        (payload.get("data") or {})
        .get("Catalog", {})
        .get("searchStore", {})
        .get("elements")
        or []
    )
    now = datetime.now(timezone.utc)
    items: list[dict[str, str]] = []

    for game in elements:
        promotions = game.get("promotions") or {}
        for group in promotions.get("promotionalOffers") or []:
            for offer in (group or {}).get("promotionalOffers") or []:
                discount = (offer.get("discountSetting") or {}).get("discountPercentage")
                start_raw = offer.get("startDate")
                end_raw = offer.get("endDate")
                if not start_raw or not end_raw:
                    continue
                start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                end = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
                if discount == 0 and start <= now <= end:
                    mappings = (game.get("catalogNs") or {}).get("mappings") or []
                    slug = (mappings[0].get("pageSlug") if mappings else None) or game.get("productSlug") or ""
                    url = f"https://store.epicgames.com/en-GB/p/{slug}" if slug else "https://store.epicgames.com/en-GB/free-games"
                    items.append({
                        "title": clean_title(game.get("title") or "Unknown"),
                        "url": clean_url(url),
                        "description": strip_html(game.get("description") or ""),
                        "ends": end.strftime("%Y-%m-%d %H:%M UTC"),
                        "kind": "full_game",
                    })
    return items


def fetch_gamerpower_games(limit: int = 6) -> list[dict[str, str]]:
    data = json.loads(fetch_text(GAMERPOWER_URL))
    if not isinstance(data, list):
        return []
    items: list[dict[str, str]] = []
    for entry in data[:limit]:
        title = clean_title(entry.get("title") or "Untitled")
        worth = entry.get("worth") or "N/A"
        platforms = entry.get("platforms") or "PC"
        url = entry.get("open_giveaway_url") or entry.get("gamerpower_url") or ""
        end_date = entry.get("end_date") or ""
        if url:
            label = f"{title} ({platforms}, worth {worth})" if worth != "N/A" else f"{title} ({platforms})"
            items.append({
                "title": label,
                "url": clean_url(url),
                "description": strip_html(entry.get("description") or ""),
                "ends": "" if not end_date or end_date == "N/A" else end_date[:10],
                "kind": "full_game",
            })
    return items


def _pick_atom_link(entry: ET.Element, atom_ns: dict[str, str]) -> str:
    """Prefer rel='alternate' (or missing rel) over self/enclosure links in Atom entries."""
    links = entry.findall("atom:link", atom_ns)
    for link_el in links:
        rel = (link_el.attrib.get("rel") or "alternate").lower()
        href = (link_el.attrib.get("href") or "").strip()
        if rel == "alternate" and href:
            return href
    for link_el in links:
        href = (link_el.attrib.get("href") or "").strip()
        if href:
            return href
    return ""


def fetch_rss_feed(url: str, limit: int = 8) -> list[dict[str, str]]:
    root = ET.fromstring(fetch_text(url))
    items: list[dict[str, str]] = []

    for entry in root.findall(".//item")[:limit]:
        title = clean_title(entry.findtext("title") or "")
        link = (entry.findtext("link") or "").strip()
        desc = strip_html(entry.findtext("description") or "")
        if link:
            items.append({"title": title, "url": clean_url(link), "description": desc, "ends": "", "kind": "feed"})

    if not items:
        atom_ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", atom_ns)[:limit]:
            title = clean_title(entry.findtext("atom:title", namespaces=atom_ns) or "")
            link = _pick_atom_link(entry, atom_ns)
            raw_desc = (
                entry.findtext("atom:summary", namespaces=atom_ns)
                or entry.findtext("atom:content", namespaces=atom_ns)
                or ""
            )
            desc = strip_html(raw_desc)
            if link:
                items.append({"title": title, "url": clean_url(link), "description": desc, "ends": "", "kind": "feed"})

    return items


def evaluate_find(item: dict[str, str], config: dict, category: str = "deals") -> tuple[int, str, str] | None:
    """Block gambling (deals/games), flag prize draws (deals), and score via boundary-safe matching."""
    title_and_desc = f"{item['title']} {item.get('description', '')}".lower()
    full_text = f"{title_and_desc} {item['url'].lower()}"

    if category in ("deals", "games"):
        for word in config["gambling_blocklist"]:
            if word.lower() in full_text:
                logger.info("Blocked %r (%s) — matched blocklist term %r", item["title"], item["url"], word)
                return None

    is_prize_draw = category == "deals" and any(sig.lower() in full_text for sig in config["prize_draw_signals"])

    score = 1
    reasons: list[str] = []
    watchlist_hit = False

    if item.get("kind") == "full_game":
        score += 3
        reasons.append("free full PC game")

    for term in config.get("watchlist", []):
        if matches_term(term, title_and_desc):
            score += 4
            watchlist_hit = True
            reasons.append(f"watchlist:{term}")

    for keyword, weight in config["high_value_signals"].items():
        if matches_term(keyword, title_and_desc):
            score += weight
            reasons.append(keyword)

    if is_prize_draw:
        score = min(score, 2)
        badge = "🎟️ Prize Draw"
        reasons.insert(0, "competition / entry required")
    elif watchlist_hit:
        badge = "🎯 Watchlist Hit"
    elif score >= 4:
        badge = "🔥 Top Windfall"
    elif score >= 2:
        badge = "👍 Solid Find"
    else:
        badge = "🧪 Worth a Look"

    return (score, badge, ", ".join(reasons[:3]) if reasons else "general match")


def load_seen(retention_days: int, reset: bool = False) -> dict[str, str]:
    """Load {url: YYYY-MM-DD} and prune entries older than retention_days."""
    if reset or not SEEN_FILE.exists():
        return {}
    raw = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    today_iso = date.today().isoformat()
    # Migrate gracefully if seen.json was previously a plain list
    if isinstance(raw, list):
        return {clean_url(u): today_iso for u in raw}

    cutoff = (date.today() - timedelta(days=retention_days)).isoformat()
    return {url: seen_date for url, seen_date in raw.items() if seen_date >= cutoff}


def save_seen(seen: dict[str, str]) -> None:
    SEEN_FILE.write_text(json.dumps(dict(sorted(seen.items())), indent=2) + "\n", encoding="utf-8")


ARCHIVE_SECTIONS = [
    ("tech", "Open-Source AI & Tech Repos"),
    ("games", "Free PC Games"),
    ("deals", "UK Freebies & Deals"),
]


def _md_cell(text: str) -> str:
    """Escape pipes and collapse newlines so Markdown table rows stay intact."""
    return re.sub(r"\s+", " ", (text or "").replace("|", r"\|")).strip()


def load_archive() -> dict[str, dict]:
    """Load the permanent deduplicated finds archive keyed by normalized URL."""
    if not ARCHIVE_JSON_FILE.exists():
        return {}
    return json.loads(ARCHIVE_JSON_FILE.read_text(encoding="utf-8"))


def render_archive_md(archive: dict[str, dict]) -> str:
    """Render archive.json as a clean, categorized, newest-first Markdown catalog."""
    today_iso = date.today().isoformat()
    lines = [
        "# Corvus 🐦‍⬛ Finds Archive",
        "",
        f"> Permanent, deduplicated log of all Corvus finds (**{len(archive)}** total · updated `{today_iso}`).",
        "",
    ]

    for category, heading in ARCHIVE_SECTIONS:
        rows = [entry for entry in archive.values() if entry.get("category") == category]
        rows.sort(
            key=lambda e: (e.get("first_seen", ""), e.get("score", 0), e.get("title", "").lower()),
            reverse=True,
        )
        lines.append(f"## {heading} ({len(rows)})")
        if not rows:
            lines.append("- *(No finds archived yet)*\n")
            continue

        lines.append("| Date | Badge | Find | Notes |")
        lines.append("| --- | --- | --- | --- |")
        for entry in rows:
            title = _md_cell(entry.get("title", "Untitled"))
            url = entry.get("url", "")
            link = f"[{title}]({url})" if url else title
            note_parts = [entry.get("description") or entry.get("reason") or ""]
            if entry.get("ends"):
                note_parts.append(f"Ends {entry['ends']}")
            if entry.get("fine_print"):
                note_parts.append(f"🔍 {entry['fine_print']}")
            notes = _md_cell(" · ".join(p for p in note_parts if p))
            lines.append(f"| {entry.get('first_seen', '')} | {entry.get('badge', '')} | {link} | {notes} |")
        lines.append("")

    return "\n".join(lines)


def update_archive(new_entries: list[dict]) -> int:
    """Insert unseen finds into archive.json (preserving first_seen) and regenerate archive.md."""
    archive = load_archive()
    added = 0
    for entry in new_entries:
        url = clean_url(entry["url"])
        if url not in archive:
            archive[url] = dict(entry, url=url)
            added += 1

    if added > 0 or not ARCHIVE_MD_FILE.exists():
        ARCHIVE_JSON_FILE.write_text(
            json.dumps(dict(sorted(archive.items())), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        ARCHIVE_MD_FILE.write_text(render_archive_md(archive), encoding="utf-8")
    return added


def print_archived_repos(limit: int = 20) -> None:
    """Print archived Open-Source AI & Tech repos newest-first for quick reference."""
    archive = load_archive()
    repos = [e for e in archive.values() if e.get("category") == "tech"]
    if not repos:
        print("No archived tech/AI repos yet. Run Corvus first to populate archive.json.")
        return

    repos.sort(key=lambda e: (e.get("first_seen", ""), e.get("score", 0)), reverse=True)
    print(f"Corvus Archived AI & Tech Repos (showing {min(limit, len(repos))} of {len(repos)}):")
    for entry in repos[:limit]:
        desc = f" — {entry['description']}" if entry.get("description") else ""
        print(f"- [{entry.get('first_seen', '')}] {entry.get('badge', '')} {entry.get('title', '')} ({entry.get('url', '')}){desc}")


def send_ntfy_alert(highlights: list[str], topic: str | None = None) -> bool:
    """Push high-signal finds to ntfy.sh if CORVUS_NTFY_TOPIC is configured (fail-open)."""
    resolved_topic = (topic if topic is not None else os.environ.get("CORVUS_NTFY_TOPIC", "")).strip()
    if not resolved_topic or not highlights:
        return False

    url = f"https://ntfy.sh/{urllib.parse.quote(resolved_topic, safe='')}"
    body = "\n".join(highlights[:10]).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Title": f"Corvus: {len(highlights)} top find(s)",
            "Tags": "bird,sparkles",
            "User-Agent": HEADERS["User-Agent"],
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15):
            logger.info("Sent ntfy.sh alert with %d highlight(s)", len(highlights))
            return True
    except Exception as err:
        logger.warning("ntfy.sh alert failed (continuing): %s", err)
        return False


def check_fine_print(
    item: dict[str, str],
    api_key: str | None = None,
    model: str = GEMINI_FINE_PRINT_MODEL,
) -> str | None:
    """Optional £0-tier Gemini fine-print check for top UK deals (fail-open if key absent/error)."""
    key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
    if not key:
        return None

    prompt = (
        "In 12 words or fewer, state any catch, minimum spend, new-customer restriction, "
        "or subscription auto-renewal in this UK deal. If none is mentioned, reply 'No obvious catch'.\n"
        f"Title: {item.get('title', '')}\n"
        f"Details: {item.get('description', '')}"
    )
    payload = json.dumps({
        "model": model,
        "input": prompt,
        "store": False,
        "generation_config": {"max_output_tokens": 60},
    }).encode("utf-8")
    req = urllib.request.Request(
        GEMINI_INTERACTIONS_URL,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": key,
            "User-Agent": HEADERS["User-Agent"],
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
        for step in reversed(data.get("steps") or []):
            if step.get("type") == "model_output":
                texts = [
                    part.get("text", "").strip()
                    for part in (step.get("content") or [])
                    if part.get("type") == "text" and part.get("text")
                ]
                if texts:
                    return re.sub(r"\s+", " ", " ".join(texts)).strip()[:120]
    except Exception as err:
        logger.warning("Fine-print check skipped for %r: %s", item.get("title"), err)
    return None


def _parse_feed_spec(spec: str | dict) -> tuple[str, str]:
    """Accept either a plain URL string or {'url': ..., 'category': ...} in config.json."""
    if isinstance(spec, str):
        return spec, "deals"
    return spec["url"], spec.get("category", "deals")


def print_run_stats(limit: int = 7) -> None:
    """Print a concise health summary of the last N runs from logs/runs.jsonl."""
    if not RUNS_LEDGER_FILE.exists():
        print("No run history yet (logs/runs.jsonl not found).")
        return
    lines = [ln for ln in RUNS_LEDGER_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        print("No runs recorded in logs/runs.jsonl.")
        return

    print(f"Corvus Run History (last {min(limit, len(lines))} of {len(lines)}):")
    for raw in lines[-limit:]:
        rec = json.loads(raw)
        totals = rec.get("totals", {})
        errors = [
            f"{src} ({info['error']})"
            for src, info in rec.get("sources", {}).items()
            if info.get("error")
        ]
        err_note = f" | ERRORS: {', '.join(errors)}" if errors else ""
        print(
            f"- {rec['run_id']} ({rec.get('duration_ms', 0)}ms) | "
            f"new={totals.get('new', 0)} blocked={totals.get('blocked', 0)} "
            f"deduped={totals.get('deduped', 0)} overflow={totals.get('overflow', 0)} "
            f"tracked={totals.get('tracked_urls', 0)}{err_note}"
        )


def run_radar(reset: bool = False, dry_run: bool = False) -> None:
    setup_logging()
    started = time.monotonic()
    run_id = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    logger.info("=== Run started (run_id=%s, reset=%s, dry_run=%s) ===", run_id, reset, dry_run)

    config = load_config()
    today_iso = date.today().isoformat()
    seen = load_seen(config.get("seen_retention_days", 90), reset=reset)
    seen_titles: set[str] = set()

    lines = [f"# Corvus 🐦‍⬛ Digest — {today_iso}\n"]
    highlights: list[str] = []
    archive_batch: list[dict] = []
    total_new = 0
    total_blocked = 0
    total_dupes = 0
    total_overflow = 0
    total_fine_print = 0
    source_reports: dict[str, dict] = {}

    fetchers = [
        ("Epic Games Free Now", "games", fetch_epic_free_games),
        ("Free PC Games (GamerPower)", "games", fetch_gamerpower_games),
    ]
    for name, spec in config["rss_feeds"].items():
        url, category = _parse_feed_spec(spec)
        fetchers.append((name, category, (lambda u=url: fetch_rss_feed(u, limit=8))))

    for name, category, fetcher in fetchers:
        lines.append(f"## {name}")
        stats: dict = {
            "category": category,
            "fetched": 0,
            "new": 0,
            "already_seen": 0,
            "blocked": 0,
            "deduped": 0,
            "overflow": 0,
            "error": None,
        }
        try:
            items = fetcher()
            stats["fetched"] = len(items)
        except Exception as err:
            stats["error"] = f"{type(err).__name__}: {err}"
            source_reports[name] = stats
            logger.exception("Source %r failed", name)
            lines.append(f"- *(Skipped: {err})*\n")
            continue

        evaluated: list[tuple[int, str, str, dict[str, str]]] = []
        for item in items:
            title_key = normalize_title_key(item["title"])

            if item["url"] in seen:
                if item["kind"] == "full_game" and title_key:
                    seen_titles.add(title_key)
                stats["already_seen"] += 1
                continue

            if item["kind"] == "full_game" and title_key and title_key in seen_titles:
                total_dupes += 1
                stats["deduped"] += 1
                seen[item["url"]] = today_iso
                logger.info("Deduped [%s] %r (key=%s)", name, item["title"], title_key)
                continue

            verdict = evaluate_find(item, config, category=category)
            if verdict is None:
                total_blocked += 1
                stats["blocked"] += 1
                seen[item["url"]] = today_iso
                continue

            score, badge, reason = verdict
            evaluated.append((score, badge, reason, item))
            if item["kind"] == "full_game" and title_key:
                seen_titles.add(title_key)

        evaluated.sort(key=lambda row: row[0], reverse=True)

        if not evaluated:
            lines.append("- *(Nothing new since last run)*")
        else:
            for score, badge, reason, item in evaluated[:5]:
                expiry = f" · ⏰ Ends {item['ends']}" if item.get("ends") else ""
                fine_print = ""
                fine_print_note = ""
                if category == "deals" and score >= 4:
                    fine_print = check_fine_print(item) or ""
                    if fine_print:
                        fine_print_note = f" · 🔍 {fine_print}"
                        total_fine_print += 1
                lines.append(
                    f"- **{badge}** — [{item['title']}]({item['url']}){expiry}{fine_print_note} *(why: {reason})*"
                )
                archive_batch.append({
                    "title": item["title"],
                    "url": item["url"],
                    "category": category,
                    "source": name,
                    "badge": badge,
                    "score": score,
                    "reason": reason,
                    "description": item.get("description", ""),
                    "first_seen": today_iso,
                    "ends": item.get("ends", ""),
                    "fine_print": fine_print,
                })
                if badge in ALERT_BADGES:
                    highlights.append(f"{badge} {item['title']} — {item['url']}")
                seen[item["url"]] = today_iso
                total_new += 1
                stats["new"] += 1

            for score, badge, reason, item in evaluated[5:]:
                seen[item["url"]] = today_iso
                total_overflow += 1
                stats["overflow"] += 1
                logger.info("Overflow-marked [%s] %r (score=%d, url=%s)", name, item["title"], score, item["url"])

        source_reports[name] = stats
        logger.info(
            "Source %r [%s]: fetched=%d new=%d seen=%d blocked=%d deduped=%d overflow=%d",
            name,
            category,
            stats["fetched"],
            stats["new"],
            stats["already_seen"],
            stats["blocked"],
            stats["deduped"],
            stats["overflow"],
        )
        lines.append("")

    digest = "\n".join(lines)
    duration_ms = round((time.monotonic() - started) * 1000)
    notified = False

    if not dry_run:
        DIGEST_FILE.write_text(digest, encoding="utf-8")
        save_seen(seen)
        archived_added = update_archive(archive_batch)
        notified = send_ntfy_alert(highlights)
        append_run_record({
            "run_id": run_id,
            "date": today_iso,
            "reset": reset,
            "duration_ms": duration_ms,
            "notified": notified,
            "totals": {
                "new": total_new,
                "archived": archived_added,
                "blocked": total_blocked,
                "deduped": total_dupes,
                "overflow": total_overflow,
                "fine_print_checked": total_fine_print,
                "tracked_urls": len(seen),
            },
            "sources": source_reports,
        })

    logger.info(
        "=== Run finished in %dms (dry_run=%s, notified=%s) | new=%d blocked=%d deduped=%d overflow=%d fine_print=%d tracked=%d ===",
        duration_ms,
        dry_run,
        notified,
        total_new,
        total_blocked,
        total_dupes,
        total_overflow,
        total_fine_print,
        len(seen),
    )

    print(digest)
    mode = "[DRY RUN — no files written] " if dry_run else ""
    print(
        f"{mode}Saved {total_new} new find(s) | Blocked {total_blocked} gambling item(s) | "
        f"Deduped {total_dupes} cross-source repeat(s) | Overflow-marked {total_overflow} | "
        f"Tracking {len(seen)} URLs."
    )


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Corvus — lean Python radar for free games, UK deals & AI repos.")
    parser.add_argument("--reset", action="store_true", help="Ignore seen.json and treat all fetched items as new.")
    parser.add_argument("--dry-run", action="store_true", help="Preview digest without writing seen.json, digest, or ledger.")
    parser.add_argument("--stats", nargs="?", const=7, type=int, metavar="N", help="Show health summary for the last N runs.")
    parser.add_argument("--repos", nargs="?", const=20, type=int, metavar="N", help="List the last N archived AI & tech repos.")
    args = parser.parse_args()

    if args.stats is not None:
        print_run_stats(limit=args.stats)
    elif args.repos is not None:
        print_archived_repos(limit=args.repos)
    else:
        run_radar(reset=args.reset, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
