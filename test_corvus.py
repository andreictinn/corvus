"""Stdlib unit and smoke tests for Corvus."""

import io
import json
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import corvus


class TestCorvus(unittest.TestCase):
    def setUp(self) -> None:
        self.config = corvus.load_config()

    def test_clean_url_strips_utm_case_insensitively(self) -> None:
        url = "https://example.com/deal?utm_source=rss&id=42&UTM_MEDIUM=email"
        self.assertEqual(corvus.clean_url(url), "https://example.com/deal?id=42")

    def test_normalize_title_key_preserves_hyphenated_titles(self) -> None:
        self.assertEqual(
            corvus.normalize_title_key("Monument Valley 3"),
            corvus.normalize_title_key("Monument Valley 3 (Epic Games) Giveaway"),
        )
        self.assertNotEqual(
            corvus.normalize_title_key("Spider-Man"),
            corvus.normalize_title_key("Spider-Man 2"),
        )
        self.assertNotEqual(
            corvus.normalize_title_key("Half-Life"),
            corvus.normalize_title_key("Half-Life 2"),
        )
        self.assertEqual(
            corvus.normalize_title_key("Hades - Epic Games Store"),
            corvus.normalize_title_key("Hades"),
        )

    def test_evaluate_find_100_percent_and_false_positives(self) -> None:
        # 100% signal should match normal English text
        score, badge, reason = corvus.evaluate_find(
            {"title": "100% free item", "description": "", "url": "https://ex.com/1", "kind": "feed"},
            self.config,
        )
        self.assertIn("100%", reason)
        self.assertGreaterEqual(score, 3)

        # Tech & museum posts mentioning "slots" must not be blocked as gambling
        self.assertIsNotNone(
            corvus.evaluate_find(
                {"title": "Faster Python with __slots__", "description": "Memory optimization", "url": "https://github.com/a/b", "kind": "feed"},
                self.config,
            )
        )
        self.assertIsNotNone(
            corvus.evaluate_find(
                {"title": "Free museum booking slots open", "description": "Book now", "url": "https://ex.com/2", "kind": "feed"},
                self.config,
            )
        )

        # Actual gambling must still be blocked
        self.assertIsNone(
            corvus.evaluate_find(
                {"title": "300 Free Spins No Wagering", "description": "Online slots casino", "url": "https://ex.com/3", "kind": "feed"},
                self.config,
            )
        )

        # Tech posts mentioning "competition" or "train" should not misclassify
        _, tech_badge, tech_reason = corvus.evaluate_find(
            {"title": "Open-source LLM beats competition", "description": "How to train locally", "url": "https://github.com/a/c", "kind": "feed"},
            self.config,
        )
        self.assertNotEqual(tech_badge, "🎟️ Prize Draw")
        self.assertNotIn("watchlist:train", tech_reason)

    def test_atom_feed_prefers_alternate_link_and_content_fallback(self) -> None:
        atom_xml = """<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>Test &amp;amp; Atom   Entry</title>
            <link rel="self" href="https://example.com/self.xml"/>
            <link rel="alternate" href="https://example.com/post/1?utm_source=feed"/>
            <content type="html">&lt;p&gt;Free voucher inside&lt;/p&gt;</content>
          </entry>
        </feed>"""
        with patch.object(corvus, "fetch_text", return_value=atom_xml):
            items = corvus.fetch_rss_feed("https://example.com/atom.xml")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Test & Atom Entry")
        self.assertEqual(items[0]["url"], "https://example.com/post/1")
        self.assertIn("Free voucher inside", items[0]["description"])

    def test_epic_handles_null_fields_gracefully(self) -> None:
        epic_payload = json.dumps({
            "data": {
                "Catalog": {
                    "searchStore": {
                        "elements": [
                            {"title": "Null Promo Game", "promotions": {"promotionalOffers": None}, "catalogNs": None},
                            {
                                "title": "Good Game",
                                "description": "Fun",
                                "catalogNs": None,
                                "productSlug": "good-game",
                                "promotions": {
                                    "promotionalOffers": [
                                        {
                                            "promotionalOffers": [
                                                {
                                                    "discountSetting": {"discountPercentage": 0},
                                                    "startDate": "2020-01-01T00:00:00Z",
                                                    "endDate": "2099-01-01T00:00:00Z",
                                                }
                                            ]
                                        }
                                    ]
                                },
                            },
                        ]
                    }
                }
            }
        })
        with patch.object(corvus, "fetch_text", return_value=epic_payload):
            items = corvus.fetch_epic_free_games()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Good Game")

    def test_load_seen_pruning_and_legacy_list_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            seen_p = Path(td) / "seen.json"
            old_date = (date.today() - timedelta(days=91)).isoformat()
            recent_date = (date.today() - timedelta(days=5)).isoformat()
            seen_p.write_text(json.dumps({"https://old.example": old_date, "https://new.example": recent_date}), encoding="utf-8")
            with patch.object(corvus, "SEEN_FILE", seen_p):
                loaded = corvus.load_seen(90)
            self.assertNotIn("https://old.example", loaded)
            self.assertIn("https://new.example", loaded)

            seen_p.write_text(json.dumps(["https://legacy.example/?utm_source=x"]), encoding="utf-8")
            with patch.object(corvus, "SEEN_FILE", seen_p):
                migrated = corvus.load_seen(90)
            self.assertIn("https://legacy.example/", migrated)

    def test_consecutive_runs_no_overflow_drip_cross_run_dedupe_and_logging(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            seen_p = td_path / "seen.json"
            dig_p = td_path / "digest.md"
            log_p = td_path / "logs" / "corvus.log"
            ledger_p = td_path / "logs" / "runs.jsonl"

            rss_8 = "<rss><channel>" + "".join(
                f"<item><title>Deal {i}</title><link>https://ex.com/deal/{i}</link><description>Desc {i}</description></item>"
                for i in range(1, 9)
            ) + "</channel></rss>"
            epic_day1 = [{"title": "Monument Valley 3", "url": "https://epic.com/mv3", "description": "", "ends": "2026-12-28", "kind": "full_game"}]
            gp_day2 = [{"title": "Monument Valley 3 (Epic Games) Giveaway", "url": "https://gp.com/mv3", "description": "", "ends": "2026-12-28", "kind": "full_game"}]
            mini_cfg = dict(self.config, rss_feeds={"Test RSS": "https://ex.com/rss"})

            with patch.object(corvus, "SEEN_FILE", seen_p), \
                 patch.object(corvus, "DIGEST_FILE", dig_p), \
                 patch.object(corvus, "ARCHIVE_JSON_FILE", td_path / "archive.json"), \
                 patch.object(corvus, "ARCHIVE_MD_FILE", td_path / "archive.md"), \
                 patch.object(corvus, "LOG_FILE", log_p), \
                 patch.object(corvus, "RUNS_LEDGER_FILE", ledger_p), \
                 patch.object(corvus, "load_config", return_value=mini_cfg), \
                 patch.object(corvus, "fetch_epic_free_games", return_value=epic_day1), \
                 patch.object(corvus, "fetch_gamerpower_games", return_value=[]), \
                 patch.object(corvus, "fetch_text", return_value=rss_8), \
                 redirect_stdout(io.StringIO()):
                corvus.run_radar(reset=True)

            # All 8 RSS deals + 1 Epic game = 9 tracked URLs after Run 1
            self.assertEqual(len(json.loads(seen_p.read_text(encoding="utf-8"))), 9)

            with patch.object(corvus, "SEEN_FILE", seen_p), \
                 patch.object(corvus, "DIGEST_FILE", dig_p), \
                 patch.object(corvus, "ARCHIVE_JSON_FILE", td_path / "archive.json"), \
                 patch.object(corvus, "ARCHIVE_MD_FILE", td_path / "archive.md"), \
                 patch.object(corvus, "LOG_FILE", log_p), \
                 patch.object(corvus, "RUNS_LEDGER_FILE", ledger_p), \
                 patch.object(corvus, "load_config", return_value=mini_cfg), \
                 patch.object(corvus, "fetch_epic_free_games", return_value=epic_day1), \
                 patch.object(corvus, "fetch_gamerpower_games", return_value=gp_day2), \
                 patch.object(corvus, "fetch_text", return_value=rss_8), \
                 redirect_stdout(io.StringIO()):
                corvus.run_radar(reset=False)

            # Run 2 must emit ZERO new items (no overflow drip, no GamerPower cross-run duplicate)
            digest_2 = dig_p.read_text(encoding="utf-8")
            self.assertNotIn("- **", digest_2)

            # Verify logs and structured JSONL ledger were written for both runs
            self.assertTrue(log_p.exists())
            log_text = log_p.read_text(encoding="utf-8")
            self.assertIn("Deduped [Free PC Games (GamerPower)]", log_text)
            self.assertIn("Overflow-marked [Test RSS]", log_text)

            ledger_lines = ledger_p.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(ledger_lines), 2)
            run2_record = json.loads(ledger_lines[1])
            self.assertEqual(run2_record["totals"]["new"], 0)
            self.assertEqual(run2_record["totals"]["deduped"], 1)

            # Release file handlers before TemporaryDirectory cleanup on Windows
            for h in list(corvus.logger.handlers):
                corvus.logger.removeHandler(h)
                h.close()

    def test_fetch_text_retries_once_on_503_but_not_on_404(self) -> None:
        ok_response = MagicMock()
        ok_response.__enter__.return_value = ok_response
        ok_response.read.return_value = b"ok-body"
        err_503 = urllib.error.HTTPError("https://ex.com", 503, "Service Unavailable", {}, None)

        with patch("urllib.request.urlopen", side_effect=[err_503, ok_response]) as mock_open, \
             patch("time.sleep") as mock_sleep:
            self.assertEqual(corvus.fetch_text("https://ex.com"), "ok-body")
            self.assertEqual(mock_open.call_count, 2)
            mock_sleep.assert_called_once()

        err_404 = urllib.error.HTTPError("https://ex.com/missing", 404, "Not Found", {}, None)
        with patch("urllib.request.urlopen", side_effect=err_404) as mock_open, \
             patch("time.sleep") as mock_sleep:
            with self.assertRaises(urllib.error.HTTPError):
                corvus.fetch_text("https://ex.com/missing")
            self.assertEqual(mock_open.call_count, 1)
            mock_sleep.assert_not_called()

    def test_category_scoping_and_prize_draw_score_cap(self) -> None:
        # Tech feed should NOT apply gambling blocklist or prize-draw badge
        tech_item = {
            "title": "Free casino simulator competition in Python",
            "description": "Open-source benchmark",
            "url": "https://github.com/a/b",
            "kind": "feed",
        }
        verdict = corvus.evaluate_find(tech_item, self.config, category="tech")
        self.assertIsNotNone(verdict)
        _, badge, _ = verdict
        self.assertNotEqual(badge, "🎟️ Prize Draw")

        # Deals feed SHOULD cap prize-draw score <= 2 even with a watchlist hit
        prize_item = {
            "title": "Win a Garmin watch in this free competition",
            "description": "Enter to win",
            "url": "https://ex.com/win-garmin",
            "kind": "feed",
        }
        prize_score, prize_badge, prize_reason = corvus.evaluate_find(prize_item, self.config, category="deals")
        self.assertEqual(prize_badge, "🎟️ Prize Draw")
        self.assertLessEqual(prize_score, 2)
        self.assertIn("watchlist:garmin", prize_reason)

    def test_dry_run_does_not_mutate_files_and_stats_reads_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            seen_p = td_path / "seen.json"
            dig_p = td_path / "digest.md"
            log_p = td_path / "logs" / "corvus.log"
            ledger_p = td_path / "logs" / "runs.jsonl"

            seen_p.write_text('{"https://already.example": "2026-12-27"}\n', encoding="utf-8")
            dig_p.write_text("OLD DIGEST", encoding="utf-8")

            epic = [{"title": "New Game", "url": "https://epic.com/new", "description": "", "ends": "", "kind": "full_game"}]
            mini_cfg = dict(self.config, rss_feeds={})

            buf = io.StringIO()
            with patch.object(corvus, "SEEN_FILE", seen_p), \
                 patch.object(corvus, "DIGEST_FILE", dig_p), \
                 patch.object(corvus, "LOG_FILE", log_p), \
                 patch.object(corvus, "RUNS_LEDGER_FILE", ledger_p), \
                 patch.object(corvus, "load_config", return_value=mini_cfg), \
                 patch.object(corvus, "fetch_epic_free_games", return_value=epic), \
                 patch.object(corvus, "fetch_gamerpower_games", return_value=[]), \
                 redirect_stdout(buf):
                corvus.run_radar(dry_run=True)

            self.assertIn("New Game", buf.getvalue())
            self.assertEqual(dig_p.read_text(encoding="utf-8"), "OLD DIGEST")
            self.assertNotIn("https://epic.com/new", seen_p.read_text(encoding="utf-8"))
            self.assertFalse(ledger_p.exists())

            # Test --stats output against a sample runs.jsonl
            ledger_p.parent.mkdir(parents=True, exist_ok=True)
            ledger_p.write_text(
                json.dumps({
                    "run_id": "2026-12-27T17:00:00Z",
                    "date": "2026-12-27",
                    "reset": False,
                    "duration_ms": 420,
                    "totals": {"new": 3, "blocked": 1, "deduped": 1, "overflow": 2, "tracked_urls": 25},
                    "sources": {"Epic Games Free Now": {"error": None}, "Test Feed": {"error": "URLError: timeout"}},
                }) + "\n",
                encoding="utf-8",
            )
            stats_buf = io.StringIO()
            with patch.object(corvus, "RUNS_LEDGER_FILE", ledger_p), redirect_stdout(stats_buf):
                corvus.print_run_stats(limit=5)
            out = stats_buf.getvalue()
            self.assertIn("2026-12-27T17:00:00Z", out)
            self.assertIn("420ms", out)
            self.assertIn("Test Feed", out)

            for h in list(corvus.logger.handlers):
                corvus.logger.removeHandler(h)
                h.close()

    def test_send_ntfy_alert_posts_only_when_topic_and_highlights_present(self) -> None:
        ok_resp = MagicMock()
        ok_resp.__enter__.return_value = ok_resp
        ok_resp.status = 200

        with patch("urllib.request.urlopen", return_value=ok_resp) as mock_open:
            self.assertFalse(corvus.send_ntfy_alert(["Find A"], topic=""))
            self.assertFalse(corvus.send_ntfy_alert([], topic="my-secret-topic"))
            mock_open.assert_not_called()

            self.assertTrue(corvus.send_ntfy_alert(["Find A", "Find B"], topic="my-secret-topic"))
            mock_open.assert_called_once()
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "https://ntfy.sh/my-secret-topic")
            self.assertIn(b"Find A", req.data)

        # Fail-open on network error
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            self.assertFalse(corvus.send_ntfy_alert(["Find A"], topic="my-secret-topic"))

    def test_check_fine_print_parses_v1_interactions_and_fails_open(self) -> None:
        item = {"title": "Free Coffee Voucher", "description": "New customers only, £10 min spend."}
        # Skipped cleanly when no API key is set
        self.assertIsNone(corvus.check_fine_print(item, api_key=""))

        mock_body = json.dumps({
            "id": "int_123",
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": "New customers only; £10 min spend."}],
                }
            ],
        }).encode("utf-8")
        ok_resp = MagicMock()
        ok_resp.__enter__.return_value = ok_resp
        ok_resp.read.return_value = mock_body

        with patch("urllib.request.urlopen", return_value=ok_resp) as mock_open:
            note = corvus.check_fine_print(item, api_key="test-key")
            self.assertEqual(note, "New customers only; £10 min spend.")
            req = mock_open.call_args[0][0]
            self.assertEqual(req.full_url, "https://generativelanguage.googleapis.com/v1/interactions")
            self.assertEqual(req.headers.get("X-goog-api-key"), "test-key")
            payload = json.loads(req.data.decode("utf-8"))
            self.assertEqual(payload["model"], "gemini-3.5-flash-lite")
            self.assertFalse(payload["store"])

        # Fail-open on API error
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("quota")):
            self.assertIsNone(corvus.check_fine_print(item, api_key="test-key"))

    def test_load_dotenv_sets_missing_vars_without_overriding(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_p = Path(td) / ".env"
            env_p.write_text("# comment\nTEST_CORVUS_A=hello\nTEST_CORVUS_B='quoted'\n", encoding="utf-8")
            with patch.dict("os.environ", {"TEST_CORVUS_A": "existing"}, clear=False):
                corvus.load_dotenv(env_p)
                import os
                self.assertEqual(os.environ["TEST_CORVUS_A"], "existing")
                self.assertEqual(os.environ["TEST_CORVUS_B"], "quoted")

    def test_archive_deduplicates_preserves_dates_categorizes_and_prints_repos(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            arch_json = td_path / "archive.json"
            arch_md = td_path / "archive.md"

            # Seed an existing older repo entry
            existing = {
                "https://github.com/org/old-repo": {
                    "title": "org/old-repo",
                    "url": "https://github.com/org/old-repo",
                    "category": "tech",
                    "source": "GitHub Trending",
                    "badge": "🎯 Watchlist Hit",
                    "score": 6,
                    "reason": "watchlist:mcp, ai",
                    "description": "Older MCP tool | fast",
                    "first_seen": "2026-12-01",
                    "ends": "",
                    "fine_print": "",
                }
            }
            arch_json.write_text(json.dumps(existing), encoding="utf-8")

            # Try adding a duplicate of old-repo (different date) + one new repo + one game
            new_entries = [
                {
                    "title": "org/old-repo",
                    "url": "https://github.com/org/old-repo",
                    "category": "tech",
                    "source": "GitHub Trending",
                    "badge": "👍 Solid Find",
                    "score": 2,
                    "reason": "ai",
                    "description": "Should not overwrite first_seen",
                    "first_seen": "2026-12-27",
                    "ends": "",
                    "fine_print": "",
                },
                {
                    "title": "org/new-agent",
                    "url": "https://github.com/org/new-agent",
                    "category": "tech",
                    "source": "Show HN",
                    "badge": "🔥 Top Windfall",
                    "score": 5,
                    "reason": "open source, ai",
                    "description": "Local Python agent",
                    "first_seen": "2026-12-27",
                    "ends": "",
                    "fine_print": "",
                },
                {
                    "title": "Hades",
                    "url": "https://store.epicgames.com/en-GB/p/hades",
                    "category": "games",
                    "source": "Epic Games Free Now",
                    "badge": "🎯 Watchlist Hit",
                    "score": 8,
                    "reason": "free full PC game, watchlist:hades",
                    "description": "Roguelike",
                    "first_seen": "2026-12-27",
                    "ends": "2026-12-30",
                    "fine_print": "",
                },
            ]

            with patch.object(corvus, "ARCHIVE_JSON_FILE", arch_json), \
                 patch.object(corvus, "ARCHIVE_MD_FILE", arch_md):
                added = corvus.update_archive(new_entries)
                self.assertEqual(added, 2)

                saved = json.loads(arch_json.read_text(encoding="utf-8"))
                self.assertEqual(len(saved), 3)
                # Original date preserved (no duplicate, no overwrite)
                self.assertEqual(saved["https://github.com/org/old-repo"]["first_seen"], "2026-12-01")

                md = arch_md.read_text(encoding="utf-8")
                self.assertIn("## Open-Source AI & Tech Repos", md)
                self.assertIn("## Free PC Games", md)
                # Newer repo appears before older repo, and pipe in description is escaped
                self.assertLess(md.index("org/new-agent"), md.index("org/old-repo"))
                self.assertIn(r"Older MCP tool \| fast", md)

                buf = io.StringIO()
                with redirect_stdout(buf):
                    corvus.print_archived_repos(limit=10)
                out = buf.getvalue()
                self.assertIn("org/new-agent", out)
                self.assertIn("org/old-repo", out)
                self.assertNotIn("Hades", out)


if __name__ == "__main__":
    unittest.main()
