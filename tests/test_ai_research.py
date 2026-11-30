"""Focused tests for the admin-only tools-first AI Research agent."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_research import orchestrator, report, store, tools
from ai_research.tools import ToolDenied, american_to_implied, run_tool


def _fake_kalshi(*args, **kwargs):
    return {
        "tool": "get_kalshi_market",
        "source": "kalshi_nba (public API)",
        "fetched_at": "t",
        "ok": True,
        "data": {
            "label": "kalshi_implied",
            "home_implied_pct": 61.0,
            "away_implied_pct": 39.0,
            "volume": 12345,
            "open_interest": 900,
            "home": {"prob": 61.0},
            "away": {"prob": 39.0},
            "disclaimer": "Volume is not directional.",
        },
    }


def _empty_kalshi(*args, **kw):
    return {
        "tool": "get_kalshi_market",
        "source": "kalshi",
        "fetched_at": "t",
        "ok": True,
        "data": None,
        "note": "none",
    }


class AiResearchTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        tmp = Path(self._tmpdir.name)
        self.db_path = tmp / "sports_predictions_original.db"
        conn = sqlite3.connect(str(self.db_path))
        conn.executescript(
            """
            CREATE TABLE games (
                sport TEXT, game_id TEXT, game_date TEXT,
                home_team_id TEXT, away_team_id TEXT,
                home_score INTEGER, away_score INTEGER, status TEXT
            );
            CREATE TABLE predictions (
                sport TEXT, game_id TEXT, game_date TEXT,
                home_team_id TEXT, away_team_id TEXT,
                win_probability REAL, elo_home_prob REAL,
                xgboost_home_prob REAL, glicko_home_prob REAL,
                trueskill_home_prob REAL,
                lock_pl_spread REAL, lock_xs_spread REAL,
                lock_pl_total REAL, lock_xs_total REAL,
                lock_card_json TEXT, locked INTEGER, created_at TEXT
            );
            CREATE TABLE price_snapshots (
                sport TEXT, game_id TEXT, game_date TEXT,
                home_ml INTEGER, away_ml INTEGER, spread REAL, total REAL,
                spread_price_home INTEGER, spread_price_away INTEGER,
                over_price INTEGER, under_price INTEGER,
                ml_estimated INTEGER, captured_at TEXT
            );
            CREATE TABLE betting_lines (
                sport TEXT, game_id TEXT, game_date TEXT,
                home_moneyline INTEGER, away_moneyline INTEGER,
                spread REAL, total REAL
            );
            CREATE TABLE injuries (
                sport TEXT, team_name TEXT, player_name TEXT, position TEXT,
                status TEXT, injury_type TEXT, return_date TEXT, last_updated TEXT
            );
            """
        )
        card = {
            "home_moneyline": -150,
            "away_moneyline": 130,
            "spread": -3.5,
            "total": 220.5,
            "glicko2_prob": 0.62,
            "trueskill_prob": 0.58,
            "elo_prob": 0.55,
            "xgb_prob": 0.60,
            "ensemble_prob": 0.59,
            "our_spread": -4.0,
        }
        conn.execute(
            """INSERT INTO predictions VALUES
               ('NBA','g1','2099-12-01','Celtics','Lakers',
                0.59,0.55,0.60,0.62,0.58,-4.0,-3.0,220.0,221.0,?,1,'2099-11-30T12:00:00')""",
            (json.dumps(card),),
        )
        conn.execute(
            """INSERT INTO games VALUES
               ('NBA','g1','2099-12-01','Celtics','Lakers',NULL,NULL,'scheduled')"""
        )
        conn.execute(
            """INSERT INTO price_snapshots VALUES
               ('NBA','g1','2099-12-01',-140,120,-3.0,219.5,-110,-110,-110,-110,0,'2099-11-29T10:00:00')"""
        )
        conn.execute(
            """INSERT INTO price_snapshots VALUES
               ('NBA','g1','2099-12-01',-150,130,-3.5,220.5,-110,-110,-110,-110,0,'2099-11-30T10:00:00')"""
        )
        for i, (hs, aws, g2) in enumerate([(110, 100, 0.7), (90, 100, 0.4), (105, 100, 0.55)]):
            gid = f"past{i}"
            conn.execute(
                """INSERT INTO games VALUES
                   ('NBA',?,?, 'Celtics','Lakers',?,?, 'final')""",
                (gid, f"2099-11-{10 + i:02d}", hs, aws),
            )
            conn.execute(
                """INSERT INTO predictions
                   (sport, game_id, game_date, home_team_id, away_team_id,
                    win_probability, elo_home_prob, xgboost_home_prob,
                    glicko_home_prob, trueskill_home_prob, lock_pl_spread, lock_card_json, locked, created_at)
                   VALUES ('NBA',?,?, 'Celtics','Lakers', ?,?,?,?,?, -3.0, '{}', 1, ?)""",
                (gid, f"2099-11-{10 + i:02d}", g2, g2, g2, g2, g2, f"2099-11-{10 + i:02d}T00:00:00"),
            )
        conn.commit()
        conn.close()

        self._env = mock.patch.dict(os.environ, {"AI_RESEARCH_DB_PATH": str(self.db_path)})
        self._env.start()
        self._cache = mock.patch.object(store, "cache_dir", lambda: tmp / "cache_ai")
        self._cache.start()
        tools.clear_cache()

    def tearDown(self):
        self._cache.stop()
        self._env.stop()
        self._tmpdir.cleanup()

    def test_american_to_implied(self):
        self.assertAlmostEqual(american_to_implied(-110), 110 / 210)
        self.assertAlmostEqual(american_to_implied(100), 0.5)
        self.assertIsNone(american_to_implied(None))

    def test_write_tools_denied(self):
        with self.assertRaises(ToolDenied):
            run_tool("place_bet", amount=10)
        with self.assertRaises(ToolDenied):
            run_tool("write_prediction", game_id="x")
        with self.assertRaises(ToolDenied):
            run_tool("delete_data")

    def test_efficiency_not_hard_clamped_to_99(self):
        # Large PL home favorite should not force 99% via the old /20 clamp.
        class Row(dict):
            def keys(self):
                return super().keys()

        row = Row(
            sport="NBA",
            lock_pl_spread=-12.0,
            glicko_home_prob=None,
            trueskill_home_prob=None,
            elo_home_prob=None,
            xgboost_home_prob=None,
            win_probability=None,
        )
        # Force efficiency path (no other probs / no card %)
        p = tools._home_prob("efficiency", row, {})
        self.assertIsNotNone(p)
        self.assertLess(p, 0.99)
        self.assertGreater(p, 0.5)

    def test_site_checks_tool(self):
        class FakeResp:
            status_code = 200
            text = "<html><head><title>ok</title></head><body><h1>ok</h1></body></html>"

        class FakeSession:
            def __init__(self):
                self.headers = {}

            def get(self, url, timeout=12, allow_redirects=True):
                return FakeResp()

        with mock.patch("requests.Session", FakeSession):
            out = tools.run_site_checks(sport="NBA", base_url="http://127.0.0.1:5122")
        self.assertTrue(out["ok"])
        self.assertGreaterEqual(out["data"]["pages_checked"], 3)
        self.assertIn("errors", out["data"])

    def test_site_checker_runner_wraps_audit(self):
        from ai_research import site_checker_runner

        class FakeCheck:
            def __init__(self, status, label, message, auditor="routes"):
                self.status = status
                self.label = label
                self.message = message
                self.auditor = auditor
                self.url = ""

        class FakeReport:
            run_id = "r1"
            timestamp = "t"
            base_url = "http://127.0.0.1:5122"
            duration = 1.2
            overall = "FAIL"
            checks = [FakeCheck("FAIL", "dead page", "/nba-picks broke", "routes")]
            passes = []
            warnings = []
            failures = checks

            def summary(self):
                return "FAIL — 0 passed, 0 warnings, 1 failures"

        with mock.patch("qa.site_checker.run_audit", return_value=FakeReport()):
            with mock.patch("qa.site_checker.save_reports", return_value=(None, None, None, None)):
                out = site_checker_runner.run_site_checker(mode="quick", mark_daily=True)
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["fail_count"], 1)
        self.assertTrue(site_checker_runner.daily_already_ran())
        latest = site_checker_runner.load_latest()
        self.assertIsNotNone(latest)

    def test_model_projections_and_books_labels(self):
        proj = tools.get_model_projections("g1", "NBA")
        self.assertTrue(proj["ok"])
        names = [m["name"] for m in proj["data"]["models"]]
        self.assertEqual(
            names,
            ["Grinder2", "Takedown", "Edge", "XSharp", "Sharp Consensus", "Efficiency"],
        )
        books = tools.get_book_odds("g1", "NBA")
        self.assertTrue(books["ok"])
        self.assertEqual(books["data"]["label"], "sportsbook_implied")
        self.assertEqual(books["data"]["home_ml"], -150)
        self.assertIsNotNone(books["data"]["home_implied_pct"])

    def test_kalshi_and_book_not_confused(self):
        with mock.patch.dict(tools.TOOL_REGISTRY, {"get_kalshi_market": _fake_kalshi}):
            with mock.patch.object(tools, "get_kalshi_market", _fake_kalshi):
                cmp_ = tools.compare_pl_books_kalshi("g1", "NBA")
        self.assertTrue(cmp_["ok"])
        d = cmp_["data"]
        self.assertIn("sportsbook_implied_home_pct", d)
        self.assertIn("kalshi_implied_home_pct", d)
        self.assertEqual(d["kalshi_implied_home_pct"], 61.0)
        self.assertIsNotNone(d["sportsbook_implied_home_pct"])
        self.assertNotEqual(d["sportsbook_implied_home_pct"], d["kalshi_implied_home_pct"])
        self.assertIn("Kalshi", d.get("disclaimer") or "")
        self.assertEqual(d.get("kalshi", {}).get("label"), "kalshi_implied")
        self.assertEqual(d.get("books", {}).get("label"), "sportsbook_implied")

    def test_price_history_movement(self):
        hist = tools.get_price_history("g1", "NBA")
        self.assertTrue(hist["ok"])
        self.assertIsNotNone(hist["data"]["home_implied_move_pp"])
        self.assertIn("sportsbook", (hist["data"]["note"] or "").lower())

    def test_compare_models_agreement(self):
        cmp_ = tools.compare_models("g1", "NBA")
        self.assertTrue(cmp_["ok"])
        self.assertIsNotNone(cmp_["data"]["max_gap_pp"])
        self.assertIn(
            cmp_["data"]["agreement"],
            {"unanimous", "strong", "lean", "split", "insufficient_data"},
        )

    def test_orchestrator_today_writes_audit(self):
        with mock.patch.dict(tools.TOOL_REGISTRY, {"get_kalshi_market": _empty_kalshi}):
            with mock.patch.object(tools, "get_kalshi_market", _empty_kalshi):
                result = orchestrator.run_research(intent="today", sport="NBA", message="")
        self.assertTrue(result["ok"])
        self.assertTrue(result["audit"])
        tools_used = {s["tool"] for s in result["audit"]}
        self.assertTrue(
            "scan_value_gaps" in tools_used or "list_upcoming_games" in tools_used
        )
        self.assertIn("calibrated", result["report"]["confidence_note"].lower())
        self.assertFalse(result["report"]["agent"]["can_modify_models"])
        self.assertFalse(result["report"]["agent"]["can_place_bets"])
        self.assertIsNotNone(store.get_report(result["run_id"]))

    def test_report_qualitative_confidence(self):
        built = report.build_report(
            intent="today",
            title="t",
            sport="NBA",
            audit=[{"tool": "x", "source": "y", "ok": True, "at": "t"}],
            evidence={
                "games": [],
                "findings": ["a"],
                "missing_books": True,
                "agreement": "split",
                "split_models": True,
            },
        )
        self.assertIn("qualitative", built["confidence"].lower())
        self.assertIn("calibrated", built["confidence_note"].lower())

    def test_admin_gate_403(self):
        from flask import Flask
        from ai_research.views import bp

        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test"
        app.register_blueprint(bp)

        class Anon:
            is_authenticated = False
            is_admin = False

        with mock.patch("ai_research.views.current_user", Anon()):
            client = app.test_client()
            r = client.post("/ai-research/api/run", json={"intent": "today"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json()["error"], "admin_only")

    def test_admin_gate_allows_admin(self):
        from flask import Flask
        from ai_research.views import bp

        app = Flask(__name__)
        app.config["SECRET_KEY"] = "test"
        # Minimal template folder so page would work; API path only here
        app.register_blueprint(bp)

        class Admin:
            is_authenticated = True
            is_admin = True

        with mock.patch("ai_research.views.current_user", Admin()):
            with mock.patch.dict(tools.TOOL_REGISTRY, {"get_kalshi_market": _empty_kalshi}):
                with mock.patch.object(tools, "get_kalshi_market", _empty_kalshi):
                    client = app.test_client()
                    r = client.post(
                        "/ai-research/api/run",
                        json={"intent": "today", "sport": "NBA", "async": False},
                    )
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertIsNone(body["report"]["agent"]["llm"])


if __name__ == "__main__":
    unittest.main()
