"""Small deterministic competition-shaped CSVs for tests without raw data."""
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def nfl_data(tmp_path, monkeypatch):
    """Write the nine input files under tmp_path and isolate all generated files."""
    from nfl import ozellikler, sezon, veri

    rng = np.random.default_rng(2027)
    data_dir = tmp_path / "data"
    output_dir = tmp_path / "nfl-output"
    cache_dir = output_dir / "cache"
    data_dir.mkdir()

    player_ids = np.arange(100_000, 100_060)
    draft_years = np.resize(np.array([2023, 2024, 2025]), len(player_ids))
    positions = np.resize(np.array(["G", "DE", "WR", "CB", "TE", "RB"]), len(player_ids))
    players = pd.DataFrame({
        "nfl_id": player_ids,
        "draft_year": draft_years,
        "nfl_position": positions,
        "draft_overall_pick": [np.nan if i % 10 == 0 else i + 1 for i in range(60)],
        "draft_round": [np.nan if i % 10 == 0 else (i % 7) + 1 for i in range(60)],
        "birth_date": [f"1999-{(i % 12) + 1:02d}-15" for i in range(60)],
    })
    players.to_csv(data_dir / "players.csv", index=False)

    career_rows = []
    for i, (player_id, year) in enumerate(zip(player_ids, draft_years)):
        seasons = 2025 - year + 1
        available_games = 17 * seasons
        starts = min(available_games, int(available_games * (0.2 + 0.6 * rng.random())))
        if i == 1:  # 2024 draft class: exactly 17 / 34 = 0.5.
            starts = 17
        if i == 4:  # Same denominator, just below the inclusive 0.5 threshold.
            starts = 16
        cohort_index, cohort_offset = divmod(i, 3)
        career_rows.append({
            "nfl_id": player_id,
            "career_games_started": starts,
            "career_games_active": min(available_games, starts + (i % 5)),
            "ap_all_pro_1st_team": int(i % 17 == 0),
            "ap_all_pro_2nd_team": int(i % 19 == 0),
            "pro_bowl_original_ballot": int(i % 13 == 0),
            "career_offensive_snaps": int((100 + 10 * cohort_index + 2 * cohort_offset) * seasons),
            "career_defensive_snaps": int((50 + 5 * cohort_index + cohort_offset) * seasons),
        })
    pd.DataFrame(career_rows).to_csv(data_dir / "player_career_successes.csv", index=False)

    measures = list(veri.COMBINE_MEASURES)
    combine = pd.DataFrame({
        "nfl_id": player_ids,
        "draft_year": draft_years,
        "ngs_athleticism_score": 50 + rng.normal(0, 8, len(player_ids)),
        **{name: 1 + i + rng.normal(0, 0.2, len(player_ids))
           for i, name in enumerate(measures)},
    })
    combine.to_csv(data_dir / "combine_results.csv", index=False)

    combine_tracking = []
    drills = ["FORTY_YARD_DASH", "THREE_CONE_DRILL", "SHORT_SHUTTLE"]
    for i, player_id in enumerate(player_ids):
        for drill_index, drill_name in enumerate(drills):
            for attempt in range(2):
                event_id = 5000 + i * len(drills) + drill_index
                frames = 40 + i % 3
                for frame in range(frames):
                    combine_tracking.append({
                        "nfl_id": player_id,
                        "event_id": event_id,
                        "drill_name": drill_name,
                        "attempt": attempt + 1,
                        "entity_type": "PLAYER",
                        "time": f"2025-03-01T00:00:{frame // 10:02d}.{(frame % 10) * 100:03d}Z",
                        "s": 1.2 + i * 0.01 + attempt * 0.02 + frame * 0.015,
                        "a": 0.1 + i * 0.002 + frame * 0.003,
                        "dir": (frame + attempt) % 360,
                        "dis": 0.05 + frame * 0.004,
                        "drill_type": "RUNNING",
                    })
    pd.DataFrame(combine_tracking).to_csv(data_dir / "combine_tracking.csv", index=False)

    games = []
    player_play = []
    tracking_by_season = {year: [] for year in (2023, 2024, 2025)}
    routes = np.array(["GO", "SLANT", "OUT", "HITCH"])
    for season_index, season_year in enumerate((2023, 2024, 2025)):
        for game_number in range(4):
            game_id = season_year * 10 + game_number
            games.append({"game_id": game_id, "season": season_year, "season_type": "REG"})
            for play_number in range(20):
                play_id = play_number + 1
                player_id = int(player_ids[(game_number * 20 + play_number + season_index) % 60])
                player_play.append({
                    "game_id": game_id,
                    "play_id": play_id,
                    "nfl_id": player_id,
                    "team_abbr": "AAA",
                    "possession_team": "AAA",
                    "target": str(play_number % 3 == 0).upper(),
                    "rec_yards": float(play_number % 9),
                    "rush_yards": float(play_number % 5),
                    "route_ran": routes[play_number % len(routes)],
                    "play_direction": "left" if play_number % 2 else "right",
                    "pressure_allowed": str(play_number % 7 == 0).upper(),
                    "sack": int(play_number % 11 == 0),
                    "tackle": int(play_number % 4 == 0),
                })
                for frame in range(40):
                    tracking_by_season[season_year].append({
                        "game_id": game_id,
                        "play_id": play_id,
                        "nfl_id": player_id,
                        "time": f"202{season_index}-09-01T00:00:{frame // 10:02d}.{(frame % 10) * 100:03d}Z",
                        "x": 20.0 + frame * 0.15,
                        "y": 22.0 + (frame % 5) * 0.03,
                        "s": 1.0 + frame * 0.02,
                        "a": 0.2 + frame * 0.01,
                        "event": "ball_snap" if frame == 0 else "run",
                    })

    pd.DataFrame(games).to_csv(data_dir / "games.csv", index=False)
    pd.DataFrame(player_play).to_csv(data_dir / "player_play.csv", index=False)
    for season_year, rows in tracking_by_season.items():
        pd.DataFrame(rows).to_csv(data_dir / f"game_tracking_{season_year}.csv", index=False)

    monkeypatch.setattr(veri, "DATA", data_dir)
    monkeypatch.setattr(veri, "OUT", output_dir)
    monkeypatch.setattr(ozellikler, "OUT", output_dir)
    monkeypatch.setattr(ozellikler, "CACHE", cache_dir)
    monkeypatch.setattr(sezon, "OUT", output_dir)
    monkeypatch.setattr(sezon, "CACHE", cache_dir)

    return {
        "data_dir": data_dir,
        "output_dir": output_dir,
        "cache_dir": cache_dir,
        "player_ids": player_ids,
        "measures": measures,
    }
