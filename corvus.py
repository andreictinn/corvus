"""Corvus v0.3 — Lean Python radar for free PC games, UK windfalls & open-source AI."""

import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.json"
SEEN_FILE = BASE_DIR / "seen.json"
DIGEST_FILE = BASE_DIR / "latest_digest.md"

EPIC_URL = (
    "https://store-site-backend-static.ak.epicgames.com/"
    "freeGamesPromotions?locale=en-GB&country=GB&allowCountries=GB"
)
GAMERPOWER_URL = "https://www.gamerpower.com/api/giveaways?platform=pc&type=game"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CorvusRadar/0.3)"}


def load_config() -> dict:
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as response:
        return response.read().decode("utf-8", errors="replace")


def clean_url(url: str) -> str:
    """Strip utm_* tracking parameters so duplicate links normalize cleanly."""
    parsed = urllib.parse.urlsplit(url.strip())
    params = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    ]
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(params)))


def strip_html(raw: str, max_len: int = 180) -> str:
    """Convert raw RSS HTML descriptions into concise plain text."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return (text[: max_len - 1] + "…") if len(text) > max_len else text


def normalize_title_key(title: str) -> str:
    """Normalize a game title to catch cross-source duplicates (e.g. Epic vs GamerPower)."""
    base = re.split(r"\(|—|-|giveaway", title.lower(), maxsplit=1)[0]
    return re.sub(r"[^a-z0-9]+", "", base)


def fetch_epic_free_games() -> list[dict[str, str]]:
    payload = json.loads(fetch_text(EPIC_URL))
    elements = payload.get("data", {}).get("Catalog", {}).get("searchStore", {}).get("elements", [])
    now = datetime.now(timezone.utc)
    items: list[dict[str, str]] = []

    for game in elements:
        promotions = game.get("promotions") or {}
        for group in promotions.get("promotionalOffers", []):
            for offer in group.get("promotionalOffers", []):
                discount = offer.get("discountSetting", {}).get("discountPercentage")
                start = datetime.fromisoformat(offer["startDate"].replace("Z", "+00:00"))
                end = datetime.fromisoformat(offer["endDate"].replace("Z", "+00:00"))
                if discount == 0 and start <= now <= end:
                    mappings = game.get("catalogNs", {}).get("mappings") or []
                    slug = (mappings[0].get("pageSlug") if mappings else None) or game.get("productSlug") or ""
                    url = f"https://store.epicgames.com/en-GB/p/{slug}" if slug else "https://store.epicgames.com/en-GB/free-games"
                    items.append({
                        "title": game.get("title", "Unknown"),
                        "url": clean_url(url),
                        "description": strip_html(game.get("description", "")),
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
        title = entry.get("title", "Untitled").strip()
        worth = entry.get("worth", "N/A")
        platforms = entry.get("platforms", "PC")
        url = entry.get("open_giveaway_url") or entry.get("gamerpower_url") or ""
        end_date = entry.get("end_date", "")
        if url:
            label = f"{title} ({platforms}, worth {worth})" if worth and worth != "N/A" else f"{title} ({platforms})"
            items.append({
                "title": label,
                "url": clean_url(url),
                "description": strip_html(entry.get("description", "")),
                "ends": "" if not end_date or end_date == "N/A" else end_date[:10],
                "kind": "full_game",
            })
    return items


def fetch_rss_feed(url: str, limit: int = 8) -> list[dict[str, str]]:
    root = ET.fromstring(fetch_text(url))
    items: list[dict[str, str]] = []

    for entry in root.findall(".//item")[:limit]:
        title = (entry.findtext("title") or "Untitled").strip()
        link = (entry.findtext("link") or "").strip()
        desc = strip_html(entry.findtext("description") or "")
        if link:
            items.append({"title": title, "url": clean_url(link), "description": desc, "ends": "", "kind": "feed"})

    if not items:
        atom_ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", atom_ns)[:limit]:
            title = (entry.findtext("atom:title", namespaces=atom_ns) or "Untitled").strip()
            link_el = entry.find("atom:link", atom_ns)
            link = (link_el.attrib.get("href") if link_el is not None else "").strip()
            desc = strip_html(entry.findtext("atom:summary", namespaces=atom_ns) or "")
            if link:
                items.append({"title": title, "url": clean_url(link), "description": desc, "ends": "", "kind": "feed"})

    return items


def evaluate_find(item: dict[str, str], config: dict) -> tuple[int, str, str] | None:
    """Block gambling, flag prize draws & watchlist hits, and score via whole-word matching."""
    title_and_desc = f"{item['title']} {item.get('description', '')}".lower()
    full_text = f"{title_and_desc} {item['url'].lower()}"

    if any(word in full_text for word in config["gambling_blocklist"]):
        return None

    is_prize_draw = any(sig in full_text for sig in config["prize_draw_signals"])

    score = 1
    reasons: list[str] = []
    watchlist_hit = False

    if item.get("kind") == "full_game":
        score += 3
        reasons.append("free full PC game")

    for term in config.get("watchlist", []):
        if re.search(rf"\b{re.escape(term.lower())}\b", title_and_desc):
            score += 4
            watchlist_hit = True
            reasons.append(f"watchlist:{term}")

    for keyword, weight in config["high_value_signals"].items():
        if re.search(rf"\b{re.escape(keyword.lower())}\b", title_and_desc):
            score += weight
            reasons.append(keyword)

    if is_prize_draw:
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
    SEEN_FILE.write_text(json.dumps(dict(sorted(seen.items())), indent=2), encoding="utf-8")


def run_radar(reset: bool = False) -> None:
    config = load_config()
    today_iso = date.today().isoformat()
    seen = load_seen(config.get("seen_retention_days", 90), reset=reset)
    seen_titles: set[str] = set()

    lines = [f"# Corvus 🐦‍⬛ Digest — {today_iso}\n"]
    total_new = 0
    total_blocked = 0
    total_dupes = 0

    fetchers = [
        ("Epic Games Free Now", fetch_epic_free_games),
        ("Free PC Games (GamerPower)", fetch_gamerpower_games),
    ] + [(name, (lambda u=url: fetch_rss_feed(u, limit=8))) for name, url in config["rss_feeds"].items()]

    for name, fetcher in fetchers:
        lines.append(f"## {name}")
        try:
            items = fetcher()
        except Exception as err:
            lines.append(f"- *(Skipped: {err})*\n")
            continue

        evaluated: list[tuple[int, str, str, dict[str, str]]] = []
        for item in items:
            if item["url"] in seen:
                continue

            title_key = normalize_title_key(item["title"])
            if item["kind"] == "full_game" and title_key in seen_titles:
                total_dupes += 1
                seen[item["url"]] = today_iso
                continue

            verdict = evaluate_find(item, config)
            if verdict is None:
                total_blocked += 1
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
                lines.append(f"- **{badge}** — [{item['title']}]({item['url']}){expiry} *(why: {reason})*")
                seen[item["url"]] = today_iso
                total_new += 1
        lines.append("")

    digest = "\n".join(lines)
    DIGEST_FILE.write_text(digest, encoding="utf-8")
    save_seen(seen)

    print(digest)
    print(
        f"Saved {total_new} new find(s) | Blocked {total_blocked} gambling item(s) | "
        f"Deduped {total_dupes} cross-source repeat(s) | Tracking {len(seen)} URLs."
    )


if __name__ == "__main__":
    run_radar(reset="--reset" in sys.argv)
