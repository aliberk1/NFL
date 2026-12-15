import json

import numpy as np
import pandas as pd

from nfl import gorev_b1 as B1
from nfl import gorev_b1_genisletme as G7
from nfl import sezon


def test_sezon_play_season_stats_extends_without_changing_existing_b1_columns(nfl_data):
    pp_path = nfl_data["data_dir"] / "player_play.csv"
    pp = pd.read_csv(pp_path)
    rng = np.random.default_rng(77)
    pp["peak_pressure_probability_allowed"] = rng.uniform(0.05, 0.85, size=len(pp))
    pp["separation_at_pass_forward"] = rng.uniform(1.0, 4.5, size=len(pp))
    pp["player_get_off"] = rng.uniform(0.6, 1.3, size=len(pp))
    pp["time_to_pressure"] = rng.uniform(1.8, 3.5, size=len(pp))
    pp.to_csv(pp_path, index=False)

    stats_df = sezon.play_season_stats()

    # All original B1 ROOKIE_COLS from play_season_stats must be preserved.
    for col in ["snaps", "games", "snaps_per_game", "off_share", "targets", "routes",
                "rec_yards", "rush_yards", "sacks", "tackles", "pressure_rate", "targets_per_route"]:
        assert col in stats_df.columns
    # New G7 position-specific columns must be populated.
    for col in sezon.POS_ROOKIE_EXTRA:
        assert col in stats_df.columns
        assert stats_df[col].notna().any()

    # Regression check: B1 ROOKIE_COLS list is unchanged and B1 build() uses exact same feature sets.
    assert sezon.ROOKIE_COLS == [
        "snaps", "games", "snaps_per_game", "off_share", "targets", "routes", "rec_yards",
        "rush_yards", "sacks", "tackles", "pressure_rate", "targets_per_route",
        "trk_plays", "trk_peak_s", "trk_peak_a", "trk_top_s",
    ]
    df_b1 = B1.build()
    sets_b1 = B1.feature_sets(df_b1)
    for extra_col in sezon.POS_ROOKIE_EXTRA:
        assert f"rk_{extra_col}" not in sets_b1["Çaylak"]
        assert f"rk_{extra_col}" not in sets_b1["Draft+Çaylak"]


def test_gorev_b1_genisletme_smoke_runs_with_synthetic_data_and_writes_to_temp(nfl_data):
    pp_path = nfl_data["data_dir"] / "player_play.csv"
    pp = pd.read_csv(pp_path)
    rng = np.random.default_rng(88)
    pp["peak_pressure_probability_allowed"] = rng.uniform(0.05, 0.85, size=len(pp))
    pp["separation_at_pass_forward"] = rng.uniform(1.0, 4.5, size=len(pp))
    pp["player_get_off"] = rng.uniform(0.6, 1.3, size=len(pp))
    pp["time_to_pressure"] = rng.uniform(1.8, 3.5, size=len(pp))
    pp.to_csv(pp_path, index=False)

    G7.main(["--quick"])

    out_dir = nfl_data["output_dir"] / "gorev_b1_genisletme_quick"
    assert out_dir.is_relative_to(nfl_data["output_dir"])

    for filename in [
        "RAPOR.md",
        "pozisyon_tablosu.csv",
        "ikinci_sezon.csv",
        "calisma.json",
    ]:
        assert (out_dir / filename).is_file(), f"Missing output: {filename}"

    pos_df = pd.read_csv(out_dir / "pozisyon_tablosu.csv")
    assert not pos_df.empty
    assert {"pozisyon", "draft_ci", "draft_caylak_ci", "p_holm_caylak", "p_holm_poz"}.issubset(pos_df.columns)

    y2_df = pd.read_csv(out_dir / "ikinci_sezon.csv")
    assert len(y2_df) == 2
    assert set(y2_df["gecis"]) == {
        "Çaylak → 2. sezon (2023 → 2024)",
        "2. sezon → 3. sezon (2024 → 2025)",
    }

    report_text = (out_dir / "RAPOR.md").read_text(encoding="utf-8")
    assert "Pozisyon bazında analiz" in report_text
    assert "İkinci sezon → üçüncü sezon" in report_text
    assert "H-G7a" in report_text
    assert "H-G7b" in report_text

    summary = json.loads((out_dir / "calisma.json").read_text(encoding="utf-8"))
    assert summary["quick"] is True
