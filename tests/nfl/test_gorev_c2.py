import json

import numpy as np
import pandas as pd
import torch

from nfl import gorev_c2 as C2


def test_leakage_audit_excludes_pressures_before_window_end():
    y = np.array([0, 0, 1, 1, 1, 1])
    ttp = np.array([np.nan, np.nan, 0.8, 1.2, 2.1, 3.0])

    keep, audit = C2.leakage_audit(y, ttp, window_sec=1.2)

    assert keep.tolist() == [True, True, False, False, True, True]
    assert int(audit.iloc[0]["pencere_ici_baski"]) == 2
    assert int(audit.iloc[0]["filtre_sonrasi_sizinti"]) == 0
    assert int(audit.iloc[0]["kalan_pozitif"]) == 2


def test_build_feature_table_excludes_forbidden_post_play_columns():
    n = 10
    d = dict(
        seq=np.zeros((n, 12, 6), dtype=np.float32),
        mask=np.ones((n, 12), dtype=np.float32),
        down=np.ones(n, dtype=np.float32),
        yards_to_go=np.full(n, 10.0, dtype=np.float32),
        nfl_position=np.array(["G"] * n),
        offense_formation=np.array(["SHOTGUN"] * n),
    )
    X, ctx_cols, all_cols = C2.build_feature_table(d)

    assert "dropback_duration" not in X.columns
    assert not (set(all_cols) & C2.FORBIDDEN_LEAK_COLS)
    assert set(ctx_cols).issubset(set(all_cols))
    assert len(all_cols) > len(ctx_cols)


def test_pressure_cnn_model_has_no_test_leakage(monkeypatch):
    monkeypatch.setattr(C2, "DEVICE", torch.device("cpu"))
    rng = np.random.default_rng(17)
    n_train, n_test = 24, 8
    seq = rng.normal(0.0, 1.0, size=(n_train + n_test, 12, 6)).astype(np.float32)
    mask = np.ones((n_train + n_test, 12), dtype=np.float32)
    y = np.zeros(n_train + n_test, dtype=np.int64)
    y[::4] = 1
    tr_idx = np.arange(n_train)
    te_idx = np.arange(n_train, n_train + n_test)

    ctx_clean = dict(seq=seq.copy(), mask=mask, y=y.copy())
    seq_poison = seq.copy()
    seq_poison[te_idx] = 1e6
    y_poison = y.copy()
    y_poison[te_idx] = 1 - y_poison[te_idx]
    ctx_poison = dict(seq=seq_poison, mask=mask, y=y_poison)

    m1 = C2.PressureCNNModel(seed=5, epochs=2, batch=8).fit(ctx_clean, tr_idx)
    m2 = C2.PressureCNNModel(seed=5, epochs=2, batch=8).fit(ctx_poison, tr_idx)

    np.testing.assert_allclose(m1.mu_, m2.mu_)
    np.testing.assert_allclose(m1.sd_, m2.sd_)
    p1 = m1.predict(ctx_clean, tr_idx)
    p2 = m2.predict(ctx_poison, tr_idx)
    np.testing.assert_allclose(p1, p2)
    assert np.all((p1 >= 0.0) & (p1 <= 1.0))


def test_player_season_aggregation_computes_same_and_next_season_spearman():
    nfl_id = np.array([1, 1, 2, 2, 3, 3, 4, 4] * 2)
    season = np.array([2023] * 8 + [2024] * 8)
    y = np.array([0, 0, 0, 1, 1, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1])
    pred = np.array([0.05, 0.05, 0.15, 0.15, 0.25, 0.25, 0.40, 0.40] * 2)

    agg, paired, corr_df = C2.player_season_aggregation(nfl_id, season, y, pred, min_plays=2)

    assert len(agg) == 8
    assert len(paired) == 4
    assert len(corr_df) == 2
    assert corr_df.iloc[0]["spearman_r"] > 0.8
    assert corr_df.iloc[1]["spearman_r"] > 0.8


def test_gorev_c2_smoke_runs_with_synthetic_data_and_writes_to_temp(nfl_data, monkeypatch):
    monkeypatch.setattr(C2, "DEVICE", torch.device("cpu"))

    # Add realistic play context & pressure timing + forbidden dropback_duration to synthetic CSV.
    pp_path = nfl_data["data_dir"] / "player_play.csv"
    pp = pd.read_csv(pp_path)
    rng = np.random.default_rng(99)
    pp["down"] = rng.integers(1, 5, size=len(pp))
    pp["yards_to_go"] = rng.integers(1, 16, size=len(pp))
    pp["offense_formation"] = rng.choice(["SHOTGUN", "SINGLEBACK", "EMPTY"], size=len(pp))
    is_pos = pp["pressure_allowed"].astype(str).str.upper() == "TRUE"
    ttp = np.full(len(pp), np.nan)
    pos_idx = np.flatnonzero(is_pos)
    ttp[pos_idx] = rng.uniform(1.5, 3.2, size=len(pos_idx))
    if len(pos_idx) > 0:
        ttp[pos_idx[0]] = 0.7  # intentional early pressure to test leakage filter
    pp["time_to_pressure_allowed"] = ttp
    pp["peak_pressure_probability_allowed"] = np.where(is_pos, 0.75, 0.10)
    pp["dropback_duration"] = rng.uniform(2.0, 3.5, size=len(pp))
    pp.to_csv(pp_path, index=False)

    C2.main(["--quick"])

    out_dir = nfl_data["output_dir"] / "gorev_c2_quick"
    assert out_dir.is_relative_to(nfl_data["output_dir"])

    for filename in [
        "RAPOR.md",
        "sizinti_kontrolu.csv",
        "baski_zamani_dagilimi.png",
        "katman_metrikleri.csv",
        "ozet.csv",
        "test_baglam_karsilastirma.csv",
        "zaman_testi.csv",
        "pr_egri.png",
        "oyuncu_sezon_korelasyon.csv",
        "oyuncu_baski_korelasyon.png",
        "calisma.json",
    ]:
        assert (out_dir / filename).is_file(), f"Missing output: {filename}"

    audit = pd.read_csv(out_dir / "sizinti_kontrolu.csv")
    assert int(audit.iloc[0]["pencere_ici_baski"]) == 1
    assert int(audit.iloc[0]["filtre_sonrasi_sizinti"]) == 0

    report_text = (out_dir / "RAPOR.md").read_text(encoding="utf-8")
    assert "Savunmacı görünmez" in report_text
    assert "dropback_duration" in report_text
    assert "PR-AUC" in report_text
    assert "Spearman" in report_text
    assert "H-G6" in report_text

    summary = json.loads((out_dir / "calisma.json").read_text(encoding="utf-8"))
    assert summary["quick"] is True
    assert summary["window_frames"] == 12
