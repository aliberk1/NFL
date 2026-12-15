"""Tests for player development tracking, drill prescriptions, What-If simulation, API, and assistant."""
import json

import duckdb
import httpx
from fastapi.testclient import TestClient

from app import analytics, assistant, development
from app.api import app


def _make_dev_db(db_path):
    with duckdb.connect(str(db_path)) as con:
        con.execute(
            "CREATE TABLE players (nfl_id INTEGER, display_name VARCHAR, nfl_position VARCHAR, "
            "draft_year INTEGER, draft_round INTEGER, draft_overall_pick INTEGER)"
        )
        con.execute(
            "CREATE TABLE combine_results (nfl_id INTEGER, draft_year INTEGER, ten_yd_split DOUBLE, "
            "forty DOUBLE, vertical DOUBLE, broad_jump DOUBLE, three_cone DOUBLE, "
            "short_shuttle DOUBLE, bench_reps DOUBLE)"
        )
        con.execute(
            "CREATE TABLE player_career_successes (nfl_id INTEGER, career_games_active INTEGER, "
            "career_games_started INTEGER)"
        )
        con.execute(
            "CREATE TABLE games (game_id INTEGER, season INTEGER, season_type VARCHAR)"
        )
        con.execute(
            "CREATE TABLE player_play (game_id INTEGER, play_id INTEGER, nfl_id INTEGER, "
            "team_abbr VARCHAR, tackle DOUBLE, sack DOUBLE, player_get_off DOUBLE)"
        )

        # 6 DL players: 4 starters with fast get-off (0.72) and fast 3-cone (7.0),
        # plus 1 developing DL (#9001) with strong tackles (2/game) but slow get-off (1.15) and 3-cone (7.85).
        dl_rows = [
            (9001, "Dev Prospect", "DE", 2025, 3, 75, 1.65, 4.72, 34.0, 118.0, 7.85, 4.35, 22, 16, 4),
            (9002, "Elite Edge", "DE", 2023, 1, 5, 1.50, 4.52, 38.0, 126.0, 6.90, 4.10, 28, 48, 44),
            (9003, "Starter Two", "DE", 2023, 1, 18, 1.54, 4.58, 36.0, 123.0, 7.00, 4.15, 26, 45, 38),
            (9004, "Starter Three", "DT", 2024, 2, 40, 1.58, 4.62, 35.0, 121.0, 7.05, 4.18, 25, 32, 26),
            (9005, "Starter Four", "DE", 2024, 1, 22, 1.55, 4.55, 37.0, 124.0, 6.95, 4.12, 27, 34, 28),
            (9006, "Depth DL", "DT", 2025, 6, 195, 1.68, 4.82, 31.0, 112.0, 7.60, 4.40, 20, 10, 1),
        ]
        for pid, name, pos, dy, dr, pk, ten, forty, vert, broad, cone, shut, bench, act, st_g in dl_rows:
            con.execute("INSERT INTO players VALUES (?, ?, ?, ?, ?, ?)", [pid, name, pos, dy, dr, pk])
            con.execute("INSERT INTO combine_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [pid, dy, ten, forty, vert, broad, cone, shut, bench])
            con.execute("INSERT INTO player_career_successes VALUES (?, ?, ?)", [pid, act, st_g])

        for gid, season in [(1, 2024), (2, 2025), (3, 2025)]:
            con.execute("INSERT INTO games VALUES (?, ?, 'REG')", [gid, season])

        play_seq = 1
        for pid, _, _, _, _, _, _, _, _, _, _, _, _, _, _ in dl_rows:
            get_off = 1.15 if pid == 9001 else (1.10 if pid == 9006 else 0.72)
            tackles = 2.0 if pid in (9001, 9002, 9003) else 0.5
            sacks = 1.0 if pid in (9002, 9003, 9004, 9005) else 0.0
            for gid in (2, 3):
                for rep in range(3):
                    con.execute(
                        "INSERT INTO player_play VALUES (?, ?, ?, 'AAA', ?, ?, ?)",
                        [gid, play_seq, pid, tackles if rep == 0 else 0.0, sacks if rep == 0 else 0.0, get_off],
                    )
                    play_seq += 1


def test_direction_aware_percentile():
    vals = [4.40, 4.50, 4.60, 4.70, 4.80]
    # Lower forty / get-off / pressure_allowed_rate must receive higher percentile.
    fast_pct = development._empirical_percentile(vals, 4.42, higher_is_better=False)
    slow_pct = development._empirical_percentile(vals, 4.78, higher_is_better=False)
    assert fast_pct > slow_pct
    assert fast_pct >= 75.0
    assert slow_pct <= 25.0

    # Higher tackles / separation / vertical must receive higher percentile.
    high_pct = development._empirical_percentile(vals, 4.78, higher_is_better=True)
    low_pct = development._empirical_percentile(vals, 4.42, higher_is_better=True)
    assert high_pct > low_pct


def test_development_diagnosis_drills_and_what_if(tmp_path, monkeypatch):
    db_path = tmp_path / "dev.duckdb"
    _make_dev_db(db_path)
    monkeypatch.setattr(analytics, "DB", db_path)
    monkeypatch.setattr(analytics, "ROOT", tmp_path)

    payload = analytics.player_development(9001)
    assert payload["kind"] == "player_development"
    data = payload["data"]
    assert data["status"] == "ok"
    assert data["player"]["display_name"] == "Dev Prospect"
    assert data["development_timeline"]["when_develops"]

    strength_keys = {d["key"] for d in data["strengths"]}
    weak_keys = {d["key"] for d in data["weaknesses"]}
    assert "tackles_per_game" in strength_keys
    assert "player_get_off_mean" in weak_keys
    assert "three_cone" in weak_keys

    plan_keys = {c["metric_key"] for c in data["training_plan"]}
    assert "player_get_off_mean" in plan_keys or "three_cone" in plan_keys
    assert all(len(c["drills"]) == 3 for c in data["training_plan"])

    # What-If simulation: improving weak metrics to starter median increases readiness score.
    baseline = data["what_if"]["baseline_score"]
    improved_all = data["what_if"]["all_weaknesses_to_starter_score"]
    assert improved_all >= baseline

    sim = analytics.player_development(9001, adjustments={"player_get_off_mean": 0.72, "three_cone": 7.0})["data"]
    assert sim["what_if"]["custom_simulated_score"] > baseline
    assert sim["what_if"]["custom_gain_pp"] > 0


def test_development_demo_mode_blocked(tmp_path, monkeypatch):
    db_path = tmp_path / "demo.duckdb"
    db_path.touch()
    (tmp_path / "catalog.json").write_text(json.dumps({"demo": True}), encoding="utf-8")
    monkeypatch.setattr(analytics, "DB", db_path)
    monkeypatch.setattr(analytics, "ROOT", tmp_path)

    payload = analytics.player_development(9001)
    assert payload["data"]["status"] == "demo_unavailable"


def test_development_api_endpoint_and_not_found(tmp_path, monkeypatch):
    db_path = tmp_path / "dev.duckdb"
    _make_dev_db(db_path)
    monkeypatch.setattr(analytics, "DB", db_path)
    monkeypatch.setattr(analytics, "ROOT", tmp_path)

    client = TestClient(app)
    ok_resp = client.get("/players/9001/development")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["data"]["player"]["nfl_id"] == 9001

    miss_resp = client.get("/players/999999/development")
    assert miss_resp.status_code == 404


def test_assistant_player_development_tool_works_with_numeric_guard(tmp_path, monkeypatch):
    db_path = tmp_path / "dev.duckdb"
    _make_dev_db(db_path)
    monkeypatch.setattr(analytics, "DB", db_path)
    monkeypatch.setattr(analytics, "ROOT", tmp_path)
    monkeypatch.setenv("NFL_LLM_API_KEY", "test")
    monkeypatch.setenv("NFL_LLM_MODEL", "test")

    dev_data = analytics.player_development(9001)["data"]
    score = dev_data["readiness"]["current_score"]

    replies = [
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-dev", "type": "function", "function": {
                "name": "player_development", "arguments": '{"nfl_id": 9001}',
            },
        }]},
        {"role": "assistant", "content": f"Dev Prospect için güncel hazırlık skoru {score}. Ball-Snap Reaction Starts drili önerilir."},
    ]

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, url, headers, json):
            return httpx.Response(200, json={"choices": [{"message": replies.pop(0)}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(assistant.httpx, "Client", FakeClient)
    res = assistant.answer("Dev Prospect ne zaman gelişir, hangi antrenmanı yapmalı?")
    assert str(score) in res["answer"]
    assert res["evidence"][0]["tool"] == "player_development"
