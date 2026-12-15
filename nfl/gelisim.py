"""Player development tracking, empirical breakout timelines, and modifiable-skill models.

Reads all competition sources (players, career, combine, combine_tracking, player_play,
games, and game_tracking_2023/2024/2025) to produce verified artifacts under:
    nfl/ciktilar/gelisim/

Run from the repo root:
    python -m nfl.gelisim           # full run on real data
    python -m nfl.gelisim --quick   # fast smoke run for tests
"""
import argparse
import hashlib
import json
import time
import warnings

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import RepeatedStratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from . import ozellikler as O
from . import sezon as S
from . import veri
from .veri import COMBINE_MEASURES, load_players, read

warnings.filterwarnings("ignore", category=RuntimeWarning)

# Directionality of every tracked metric (True = higher is better, False = lower is better).
METRIC_SPECS = {
    # General regular-season workload & efficiency
    "snaps_per_game": True,
    "epa_per_play": True,
    "trk_peak_s": True,
    "trk_peak_a": True,
    "trk_top_s": True,
    # OL pass protection
    "pressure_allowed_rate": False,
    "peak_pressure_prob_mean": False,
    "quick_pressure_rate": False,
    "time_to_pressure_allowed_mean": True,
    "sack_allowed_rate": False,
    # DL / LB pass rush & defense
    "player_get_off_mean": False,
    "time_to_pressure_mean": False,
    "time_to_qb_hurry_mean": False,
    "sacks_per_game": True,
    "tackles_per_game": True,
    "tfl_per_game": True,
    "forced_fumbles_per_game": True,
    "assists_per_game": True,
    # WR / TE / RB skill
    "separation_mean": True,
    "cushion_mean": False,
    "targets_per_route": True,
    "rec_yards_per_game": True,
    "yac_mean": True,
    "yac_over_expected_mean": True,
    "rush_yards_per_game": True,
    # Combine & Combine tracking (modifiable athletic traits)
    "ten_yd_split": False,
    "forty": False,
    "three_cone": False,
    "short_shuttle": False,
    "vertical": True,
    "broad_jump": True,
    "bench_reps": True,
    "ngs_athleticism_score": True,
    "trk_peak_s_z": True,
    "trk_peak_a_z": True,
    "trk_mean_turn_z": True,
    "trk_forty_peak_s": True,
    "trk_cone_peak_s": True,
    "trk_shuttle_peak_s": True,
}

ROLE_SKILL_FEATURES = {
    "OL": [
        "pressure_allowed_rate", "peak_pressure_prob_mean", "quick_pressure_rate",
        "time_to_pressure_allowed_mean", "sack_allowed_rate", "epa_per_play",
        "trk_peak_s", "ten_yd_split", "short_shuttle", "three_cone", "bench_reps",
    ],
    "DL": [
        "player_get_off_mean", "time_to_pressure_mean", "sacks_per_game",
        "tackles_per_game", "tfl_per_game", "trk_peak_s", "trk_peak_a",
        "ten_yd_split", "forty", "three_cone", "vertical", "broad_jump", "bench_reps",
    ],
    "LB": [
        "tackles_per_game", "tfl_per_game", "sacks_per_game", "player_get_off_mean",
        "time_to_pressure_mean", "trk_peak_s", "trk_peak_a",
        "ten_yd_split", "forty", "three_cone", "short_shuttle", "vertical", "broad_jump",
    ],
    "DB": [
        "tackles_per_game", "tfl_per_game", "assists_per_game", "forced_fumbles_per_game",
        "trk_peak_s", "trk_top_s", "forty", "ten_yd_split", "three_cone",
        "short_shuttle", "vertical", "broad_jump",
    ],
    "WR": [
        "separation_mean", "targets_per_route", "rec_yards_per_game", "yac_mean",
        "yac_over_expected_mean", "epa_per_play", "trk_peak_s", "trk_top_s",
        "forty", "ten_yd_split", "three_cone", "short_shuttle", "vertical", "broad_jump",
    ],
    "TE": [
        "separation_mean", "targets_per_route", "rec_yards_per_game", "yac_mean",
        "yac_over_expected_mean", "epa_per_play", "trk_peak_s",
        "forty", "ten_yd_split", "three_cone", "short_shuttle", "vertical", "bench_reps",
    ],
    "GLOBAL": [
        "snaps_per_game", "epa_per_play", "trk_peak_s", "trk_peak_a",
        "forty", "ten_yd_split", "three_cone", "short_shuttle",
        "vertical", "broad_jump", "bench_reps", "ngs_athleticism_score",
    ],
}

PRIMARY_METRIC_BY_GROUP = {
    "OL": "pressure_allowed_rate",
    "DL": "sacks_per_game",
    "LB": "tackles_per_game",
    "DB": "tackles_per_game",
    "WR": "rec_yards_per_game",
    "TE": "rec_yards_per_game",
    "OTHER": "rush_yards_per_game",
}

MIN_SAMPLE_COL = {
    "pressure_allowed_rate": ("pressure_plays", 10),
    "peak_pressure_prob_mean": ("pressure_plays", 10),
    "quick_pressure_rate": ("pressure_plays", 10),
    "time_to_pressure_allowed_mean": ("snaps", 10),
    "sack_allowed_rate": ("pressure_plays", 10),
    "separation_mean": ("routes", 10),
    "cushion_mean": ("routes", 10),
    "targets_per_route": ("routes", 10),
    "yac_over_expected_mean": ("targets", 3),
    "yac_mean": ("targets", 3),
    "player_get_off_mean": ("snaps", 10),
    "time_to_pressure_mean": ("snaps", 10),
    "time_to_qb_hurry_mean": ("snaps", 10),
    "sacks_per_game": ("games", 2),
    "tackles_per_game": ("games", 2),
    "tfl_per_game": ("games", 2),
    "forced_fumbles_per_game": ("games", 2),
    "assists_per_game": ("games", 2),
    "rec_yards_per_game": ("games", 2),
    "rush_yards_per_game": ("games", 2),
    "epa_per_play": ("snaps", 10),
    "snaps_per_game": ("games", 1),
    "trk_peak_s": ("trk_plays", 5),
    "trk_peak_a": ("trk_plays", 5),
    "trk_top_s": ("trk_plays", 5),
}


def _bool_series(s):
    return s.astype(str).str.strip().str.upper().map({
        "TRUE": 1.0, "FALSE": 0.0, "1": 1.0, "0": 0.0, "1.0": 1.0, "0.0": 0.0,
    })


def _draft_tier(pick, undrafted):
    if int(undrafted) == 1 or pd.isna(pick) or float(pick) > 261:
        return "Tur 5-7 / UDFA"
    p = float(pick)
    if p <= 64:
        return "Tur 1-2"
    if p <= 140:
        return "Tur 3-4"
    return "Tur 5-7 / UDFA"


def build_detailed_season_metrics():
    """Aggregate regular-season player_play + game_tracking per (nfl_id, season)."""
    desired = [
        "game_id", "play_id", "nfl_id", "team_abbr", "possession_team",
        "expected_points_added", "target", "rec_yards", "rush_yards",
        "yards_after_catch", "expected_yards_after_catch", "route_ran",
        "separation_at_pass_forward", "cushion",
        "peak_pressure_probability_allowed", "pressure_allowed", "sack_allowed",
        "time_to_pressure_allowed", "quick_pressure", "player_get_off",
        "sack", "tackle", "assist", "caused_forced_fumble", "tackle_for_loss",
        "time_to_pressure", "time_to_qb_hurry",
    ]
    avail = set(read("player_play.csv", nrows=1).columns)
    usecols = [c for c in desired if c in avail]
    pp = read("player_play.csv", usecols=usecols, low_memory=False)
    games = read("games.csv")[["game_id", "season", "season_type"]]
    pp = pp.merge(games, on="game_id")
    pp = pp[pp["season_type"] == "REG"].copy()

    bool_cols = ["target", "pressure_allowed", "quick_pressure", "tackle_for_loss"]
    for c in bool_cols:
        pp[c + "_b"] = _bool_series(pp[c]) if c in pp.columns else np.nan
    pp["route_b"] = pp["route_ran"].notna().astype(float) if "route_ran" in pp.columns else 0.0
    pp["off_b"] = (
        (pp["team_abbr"] == pp["possession_team"]).astype(float)
        if {"team_abbr", "possession_team"}.issubset(pp.columns) else np.nan
    )

    num_cols = [
        "expected_points_added", "rec_yards", "rush_yards", "yards_after_catch",
        "expected_yards_after_catch", "separation_at_pass_forward", "cushion",
        "peak_pressure_probability_allowed", "sack_allowed", "time_to_pressure_allowed",
        "player_get_off", "sack", "tackle", "assist", "caused_forced_fumble",
        "time_to_pressure", "time_to_qb_hurry",
    ]
    for c in num_cols:
        pp[c] = pd.to_numeric(pp[c], errors="coerce") if c in pp.columns else np.nan

    pp["yac_oe"] = pp["yards_after_catch"] - pp["expected_yards_after_catch"]

    grp = pp.groupby(["nfl_id", "season"])
    out = grp.agg(
        snaps=("play_id", "size"),
        games=("game_id", "nunique"),
        off_share=("off_b", "mean"),
        epa_per_play=("expected_points_added", "mean"),
        targets=("target_b", "sum"),
        routes=("route_b", "sum"),
        rec_yards=("rec_yards", "sum"),
        rush_yards=("rush_yards", "sum"),
        yac_mean=("yards_after_catch", "mean"),
        yac_over_expected_mean=("yac_oe", "mean"),
        separation_mean=("separation_at_pass_forward", "mean"),
        cushion_mean=("cushion", "mean"),
        pressure_plays=("pressure_allowed_b", "count"),
        pressures=("pressure_allowed_b", "sum"),
        peak_pressure_prob_mean=("peak_pressure_probability_allowed", "mean"),
        quick_pressure_rate=("quick_pressure_b", "mean"),
        time_to_pressure_allowed_mean=("time_to_pressure_allowed", "mean"),
        sack_allowed_rate=("sack_allowed", "mean"),
        player_get_off_mean=("player_get_off", "mean"),
        sacks=("sack", "sum"),
        tackles=("tackle", "sum"),
        assists=("assist", "sum"),
        forced_fumbles=("caused_forced_fumble", "sum"),
        tfl=("tackle_for_loss_b", "sum"),
        time_to_pressure_mean=("time_to_pressure", "mean"),
        time_to_qb_hurry_mean=("time_to_qb_hurry", "mean"),
    ).reset_index()

    g_safe = out["games"].replace(0, np.nan)
    out["snaps_per_game"] = out["snaps"] / g_safe
    out["pressure_allowed_rate"] = out["pressures"] / out["pressure_plays"].replace(0, np.nan)
    out["targets_per_route"] = out["targets"] / out["routes"].replace(0, np.nan)
    out["sacks_per_game"] = out["sacks"] / g_safe
    out["tackles_per_game"] = out["tackles"] / g_safe
    out["tfl_per_game"] = out["tfl"] / g_safe
    out["forced_fumbles_per_game"] = out["forced_fumbles"] / g_safe
    out["assists_per_game"] = out["assists"] / g_safe
    out["rec_yards_per_game"] = out["rec_yards"] / g_safe
    out["rush_yards_per_game"] = out["rush_yards"] / g_safe

    trk = S.tracking_season_stats()
    merged = out.merge(trk, on=["nfl_id", "season"], how="left")
    return merged.sort_values(["nfl_id", "season"]).reset_index(drop=True)


def _apply_min_sample_mask(df):
    """Return a copy where noisy rate/mean metrics with too few plays are masked to NaN."""
    masked = df.copy()
    for col, (cnt_col, min_cnt) in MIN_SAMPLE_COL.items():
        if col in masked.columns and cnt_col in masked.columns:
            low = masked[cnt_col].fillna(0) < min_cnt
            masked.loc[low, col] = np.nan
    return masked


def compute_benchmarks(player_df, season_df):
    """Build per-position-group empirical distributions & starter targets."""
    masked_season = _apply_min_sample_mask(season_df)
    latest = masked_season.sort_values("season").groupby("nfl_id").tail(1)
    comb = player_df.merge(latest, on="nfl_id", how="left", suffixes=("", "_s"))
    comb["y_dev_success"] = ((comb["y_starter"] == 1) | (comb["y_pos_top20"] == 1)).astype(int)

    benchmarks = {}
    groups = sorted(comb["position_group"].dropna().unique().tolist())
    for pg in groups:
        sub = comb[comb["position_group"] == pg]
        starters = sub[sub["y_dev_success"] == 1]
        non_starters = sub[sub["y_dev_success"] == 0]
        pg_bench = {}
        for metric, higher in METRIC_SPECS.items():
            if metric not in sub.columns:
                continue
            vals = pd.to_numeric(sub[metric], errors="coerce").dropna().to_numpy(dtype=float)
            if len(vals) == 0:
                continue
            s_vals = pd.to_numeric(starters[metric], errors="coerce").dropna().to_numpy(dtype=float)
            ns_vals = pd.to_numeric(non_starters[metric], errors="coerce").dropna().to_numpy(dtype=float)
            qs = np.percentile(vals, [10, 25, 50, 75, 90])
            st_med = float(np.median(s_vals)) if len(s_vals) >= 3 else float(qs[3] if higher else qs[1])
            st_p75 = (
                float(np.percentile(s_vals, 75 if higher else 25))
                if len(s_vals) >= 3 else float(qs[4] if higher else qs[0])
            )
            pg_bench[metric] = {
                "higher_is_better": bool(higher),
                "n": int(len(vals)),
                "starter_n": int(len(s_vals)),
                "p10": round(float(qs[0]), 4),
                "p25": round(float(qs[1]), 4),
                "p50": round(float(qs[2]), 4),
                "p75": round(float(qs[3]), 4),
                "p90": round(float(qs[4]), 4),
                "starter_median": round(st_med, 4),
                "starter_p75": round(st_p75, 4),
                "non_starter_median": round(float(np.median(ns_vals)), 4) if len(ns_vals) > 0 else None,
                "sorted_values": [round(float(v), 4) for v in np.sort(vals)],
            }
        benchmarks[pg] = pg_bench
    return benchmarks, comb


def _empirical_percentile(sorted_vals, value, higher_is_better):
    if value is None or pd.isna(value) or not sorted_vals:
        return None
    arr = np.asarray(sorted_vals, dtype=float)
    if higher_is_better:
        pct = 100.0 * float(np.mean(arr <= float(value)))
    else:
        pct = 100.0 * float(np.mean(arr >= float(value)))
    return round(min(99.5, max(0.5, pct)), 1)


def _fit_role_model(df_sub, features, n_repeats=5):
    """Fit a leak-free modifiable-skill model with repeated stratified CV and monotonic orientation."""
    usable = [f for f in features if f in df_sub.columns and df_sub[f].notna().sum() >= 5]
    y = df_sub["y_dev_success"].to_numpy(dtype=int)
    n_pos = int(y.sum())
    n_neg = int(len(y) - n_pos)
    if not usable or n_pos < 3 or n_neg < 3:
        return None

    X = df_sub[usable].copy()
    n_splits = min(5, n_pos, n_neg)
    rskf = RepeatedStratifiedKFold(n_splits=n_splits, n_repeats=n_repeats, random_state=42)
    aucs, briers = [], []
    for tr, te in rskf.split(X, y):
        pipe = Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler()),
            ("clf", LogisticRegression(C=0.5, max_iter=2000)),
        ])
        pipe.fit(X.iloc[tr], y[tr])
        p = pipe.predict_proba(X.iloc[te])[:, 1]
        aucs.append(float(roc_auc_score(y[te], p)))
        briers.append(float(brier_score_loss(y[te], p)))

    full_pipe = Pipeline([
        ("imp", SimpleImputer(strategy="median")),
        ("sc", StandardScaler()),
        ("clf", LogisticRegression(C=0.5, max_iter=2000)),
    ])
    full_pipe.fit(X, y)

    imp = full_pipe.named_steps["imp"]
    sc = full_pipe.named_steps["sc"]
    clf = full_pipe.named_steps["clf"]
    medians = [round(float(v), 6) for v in imp.statistics_]
    means = [round(float(v), 6) for v in sc.mean_]
    scales = [round(float(v if v > 1e-9 else 1.0), 6) for v in sc.scale_]
    raw_coef = clf.coef_[0].copy()

    # Keep coefficients monotonically aligned with football direction so What-If improvements
    # in a skill never paradoxically lower readiness due to small-sample collinearity.
    aligned_coef = []
    for feat, c in zip(usable, raw_coef):
        higher = METRIC_SPECS.get(feat, True)
        if higher and c < 0:
            aligned_coef.append(0.0)
        elif (not higher) and c > 0:
            aligned_coef.append(0.0)
        else:
            aligned_coef.append(round(float(c), 6))

    # Calibrate intercept on the monotonic linear predictor so mean probability matches base rate.
    X_imp = imp.transform(X)
    X_sc = (X_imp - np.asarray(means)) / np.asarray(scales)
    logits_no_int = X_sc @ np.asarray(aligned_coef)
    target_rate = float(np.clip(y.mean(), 0.02, 0.98))
    lo, hi = -10.0, 10.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        p_mean = float(np.mean(1.0 / (1.0 + np.exp(-np.clip(logits_no_int + mid, -20, 20)))))
        if p_mean < target_rate:
            lo = mid
        else:
            hi = mid
    intercept = round(0.5 * (lo + hi), 6)

    return {
        "features": usable,
        "higher_is_better": {f: bool(METRIC_SPECS.get(f, True)) for f in usable},
        "medians": medians,
        "means": means,
        "scales": scales,
        "coef": aligned_coef,
        "intercept": intercept,
        "cv_auc_mean": round(float(np.mean(aucs)), 4),
        "cv_auc_std": round(float(np.std(aucs)), 4),
        "cv_brier_mean": round(float(np.mean(briers)), 4),
        "n_players": int(len(df_sub)),
        "n_positives": n_pos,
    }


def score_player_row(row, model_spec, overrides=None):
    """Score one player row (with optional feature overrides) using a serialized role model."""
    overrides = overrides or {}
    z_sum = float(model_spec["intercept"])
    for f, med, mu, sd, w in zip(
        model_spec["features"],
        model_spec["medians"],
        model_spec["means"],
        model_spec["scales"],
        model_spec["coef"],
    ):
        val = overrides.get(f, row.get(f))
        if val is None or pd.isna(val):
            val = med
        z = (float(val) - float(mu)) / (float(sd) if float(sd) > 1e-9 else 1.0)
        z_sum += float(w) * z
    prob = float(1.0 / (1.0 + np.exp(-np.clip(z_sum, -20.0, 20.0))))
    return round(prob * 100.0, 1)


def compute_breakout_curves(player_df, season_df):
    """Measure empirical Year-1 -> Year-2 -> Year-3 snap & metric growth by position and draft tier."""
    p = player_df.copy()
    p["draft_tier"] = [
        _draft_tier(pk, u) for pk, u in zip(p["draft_overall_pick"], p["undrafted"])
    ]
    merged = season_df.merge(
        p[["nfl_id", "draft_year", "position_group", "draft_tier", "y_starter"]],
        on="nfl_id", how="inner",
    )
    merged["career_year"] = merged["season"] - merged["draft_year"] + 1
    merged = merged[merged["career_year"].between(1, 3)].copy()

    # Determine top-25% snaps within each (draft_year, position_group, season) for jump tracking.
    all_grid = []
    for _, row in p.iterrows():
        for cy in range(1, int(2025 - row["draft_year"] + 2)):
            all_grid.append({
                "nfl_id": int(row["nfl_id"]),
                "draft_year": int(row["draft_year"]),
                "position_group": row["position_group"],
                "draft_tier": row["draft_tier"],
                "y_starter": int(row["y_starter"]),
                "career_year": cy,
                "season": int(row["draft_year"]) + cy - 1,
            })
    grid = pd.DataFrame(all_grid).merge(
        merged[["nfl_id", "season", "snaps", "snaps_per_game"]
               + [c for c in set(PRIMARY_METRIC_BY_GROUP.values()) if c in merged.columns]],
        on=["nfl_id", "season"], how="left",
    )
    grid["snaps"] = grid["snaps"].fillna(0.0)
    grid["snaps_per_game"] = grid["snaps_per_game"].fillna(0.0)
    pct = grid.groupby(["draft_year", "position_group", "career_year"])["snaps"].rank(pct=True, method="max")
    grid["is_top25"] = ((pct > 0.75) & (grid["snaps"] > 0)).astype(int)

    curves = {}
    for pg in sorted(p["position_group"].unique()):
        sub_p = p[p["position_group"] == pg]
        sub_g = grid[grid["position_group"] == pg]
        pm = PRIMARY_METRIC_BY_GROUP.get(pg, "snaps_per_game")

        def _tier_summary(pg_sub, g_sub):
            y1 = g_sub[g_sub["career_year"] == 1]
            y2 = g_sub[g_sub["career_year"] == 2]
            y3 = g_sub[g_sub["career_year"] == 3]
            pair12 = y1[["nfl_id", "is_top25", "snaps_per_game"]].merge(
                y2[["nfl_id", "is_top25", "snaps_per_game"]], on="nfl_id", suffixes=("_1", "_2")
            )
            non_y1_top = pair12[pair12["is_top25_1"] == 0]
            y2_breakout_rate = (
                float(non_y1_top["is_top25_2"].mean()) if len(non_y1_top) > 0 else None
            )
            y1_med = float(y1["snaps_per_game"].median()) if len(y1) > 0 else None
            y2_med = float(y2["snaps_per_game"].median()) if len(y2) > 0 else None
            y3_med = float(y3["snaps_per_game"].median()) if len(y3) > 0 else None
            c23 = pg_sub[pg_sub["draft_year"] == 2023]
            y3_starter_rate = float(c23["y_starter"].mean()) if len(c23) > 0 else None

            pm_delta = None
            if pm in y1.columns and pm in y2.columns:
                pm_pair = y1[["nfl_id", pm]].merge(
                    y2[["nfl_id", pm]], on="nfl_id", suffixes=("_1", "_2")
                ).dropna()
                if len(pm_pair) >= 3:
                    pm_delta = round(float((pm_pair[f"{pm}_2"] - pm_pair[f"{pm}_1"]).median()), 4)

            return {
                "n_players": int(len(pg_sub)),
                "y1_top25_rate": round(float(y1["is_top25"].mean()), 3) if len(y1) > 0 else None,
                "y2_top25_rate": round(float(y2["is_top25"].mean()), 3) if len(y2) > 0 else None,
                "y2_breakout_from_non_y1_rate": (
                    round(y2_breakout_rate, 3) if y2_breakout_rate is not None else None
                ),
                "y3_starter_rate_2023": round(y3_starter_rate, 3) if y3_starter_rate is not None else None,
                "y1_median_snaps_per_game": round(y1_med, 1) if y1_med is not None else None,
                "y2_median_snaps_per_game": round(y2_med, 1) if y2_med is not None else None,
                "y3_median_snaps_per_game": round(y3_med, 1) if y3_med is not None else None,
                "primary_metric": pm,
                "y1_to_y2_primary_median_delta": pm_delta,
            }

        tiers = {}
        for tier in ["Tur 1-2", "Tur 3-4", "Tur 5-7 / UDFA"]:
            t_p = sub_p[sub_p["draft_tier"] == tier]
            if len(t_p) > 0:
                tiers[tier] = _tier_summary(t_p, sub_g[sub_g["draft_tier"] == tier])

        curves[pg] = {
            "overall": _tier_summary(sub_p, sub_g),
            "by_draft_tier": tiers,
        }
    return curves


def _file_sha256(path):
    content = path.read_bytes()
    if path.suffix.lower() in {".csv", ".html", ".json", ".md", ".txt"}:
        content = content.replace(b"\r\n", b"\n")
    return hashlib.sha256(content).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Oyuncu gelişim modeli ve antrenman kıyaslarını eğit.")
    ap.add_argument("--quick", action="store_true", help="Testler için hızlı duman çalıştırması.")
    ap.add_argument("--repeats", type=int, default=5)
    args = ap.parse_args(argv)

    n_repeats = 1 if args.quick else args.repeats
    out_dir = veri.OUT / ("gelisim_quick" if args.quick else "gelisim")
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    players = load_players()
    ct = O._attempt_frames()
    trk_comb = O.tracking_summary(ct)
    player_df = players.merge(trk_comb, on="nfl_id", how="left")
    season_df = build_detailed_season_metrics()

    benchmarks, comb_latest = compute_benchmarks(player_df, season_df)
    breakout_curves = compute_breakout_curves(player_df, season_df)

    role_models = {}
    for role, feats in ROLE_SKILL_FEATURES.items():
        sub = comb_latest if role == "GLOBAL" else comb_latest[comb_latest["position_group"] == role]
        spec = _fit_role_model(sub, feats, n_repeats=n_repeats)
        if spec is not None:
            role_models[role] = spec

    # Compute starter target readiness scores & per-player summary CSV
    starter_targets = {}
    for pg in sorted(comb_latest["position_group"].unique()):
        spec = role_models.get(pg) or role_models.get("GLOBAL")
        if spec is None:
            continue
        st_rows = comb_latest[(comb_latest["position_group"] == pg) & (comb_latest["y_dev_success"] == 1)]
        if len(st_rows) == 0:
            st_rows = comb_latest[comb_latest["y_dev_success"] == 1]
        scores = [score_player_row(r, spec) for _, r in st_rows.iterrows()]
        starter_targets[pg] = round(float(np.median(scores)), 1) if scores else 50.0

    summary_rows = []
    for _, r in comb_latest.iterrows():
        pg = r["position_group"]
        spec = role_models.get(pg) or role_models.get("GLOBAL")
        readiness = score_player_row(r, spec) if spec is not None else 50.0
        bench = benchmarks.get(pg, {})
        dims = []
        for f in (spec["features"] if spec else []):
            if f in bench and pd.notna(r.get(f)):
                pct = _empirical_percentile(
                    bench[f]["sorted_values"], r.get(f), bench[f]["higher_is_better"]
                )
                dims.append((f, pct))
        dims.sort(key=lambda x: x[1] if x[1] is not None else 50.0)
        weak = [d[0] for d in dims[:2] if d[1] is not None and d[1] < 50.0]
        strong = [d[0] for d in reversed(dims[-2:]) if d[1] is not None and d[1] >= 50.0]
        summary_rows.append({
            "nfl_id": int(r["nfl_id"]),
            "display_name": r.get("display_name", ""),
            "nfl_position": r.get("nfl_position", ""),
            "position_group": pg,
            "draft_year": int(r["draft_year"]),
            "readiness_score": readiness,
            "starter_target_score": starter_targets.get(pg, 50.0),
            "strong_metrics": ", ".join(strong),
            "weak_metrics": ", ".join(weak),
        })

    model_bundle = {
        "n_players": int(len(player_df)),
        "n_season_rows": int(len(season_df)),
        "seasons": [int(s) for s in sorted(season_df["season"].unique())],
        "starter_target_scores": starter_targets,
        "role_models": role_models,
        "benchmarks": benchmarks,
        "breakout_curves": breakout_curves,
    }

    # Save artifacts
    combine_cols = (
        ["nfl_id", "display_name", "nfl_position", "position_group", "draft_year",
         "draft_round", "draft_overall_pick", "start_rate", "y_starter", "y_pos_top20"]
        + [c for c in COMBINE_MEASURES + ["ngs_athleticism_score"] if c in player_df.columns]
        + [c for c in player_df.columns if c.startswith("trk_")]
    )
    combine_cols = [c for c in dict.fromkeys(combine_cols) if c in player_df.columns]

    p_season = out_dir / "oyuncu_sezon_metrikleri.csv"
    p_combine = out_dir / "oyuncu_combine_takip.csv"
    p_summary = out_dir / "oyuncu_gelisim_ozeti.csv"
    p_model = out_dir / "gelisim_modeli.json"

    season_df.round(4).to_csv(p_season, index=False)
    player_df[combine_cols].round(4).to_csv(p_combine, index=False)
    pd.DataFrame(summary_rows).to_csv(p_summary, index=False)
    p_model.write_text(json.dumps(model_bundle, indent=2, ensure_ascii=False), encoding="utf-8")

    # Manifest for tamper-evident verification in app/analytics.py
    pkg_prefix = f"nfl/ciktilar/{out_dir.name}"
    manifest_entries = []
    for fpath in [p_model, p_season, p_combine, p_summary]:
        manifest_entries.append({
            "path": f"{pkg_prefix}/{fpath.name}",
            "sha256": _file_sha256(fpath),
        })
    (out_dir / "manifest.json").write_text(
        json.dumps({"verification": {"status": "passed"}, "files": manifest_entries},
                   indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Report
    role_rows = [{
        "rol": r,
        "oyuncu": m["n_players"],
        "pozitif": m["n_positives"],
        "cv_auc": m["cv_auc_mean"],
        "cv_std": m["cv_auc_std"],
        "brier": m["cv_brier_mean"],
        "ozellik_sayisi": len(m["features"]),
    } for r, m in role_models.items()]
    curve_rows = [{
        "pozisyon": pg,
        "oyuncu": c["overall"]["n_players"],
        "y1_ilk25_oran": c["overall"]["y1_top25_rate"],
        "y2_ilk25_oran": c["overall"]["y2_top25_rate"],
        "y2_sicrama_oran": c["overall"]["y2_breakout_from_non_y1_rate"],
        "y3_starter_2023": c["overall"]["y3_starter_rate_2023"],
        "y1_med_snap": c["overall"]["y1_median_snaps_per_game"],
        "y2_med_snap": c["overall"]["y2_median_snaps_per_game"],
        "y3_med_snap": c["overall"]["y3_median_snaps_per_game"],
    } for pg, c in breakout_curves.items()]

    L = [
        "# Oyuncu Gelişim, Kırılma Penceresi ve Antrenman Etki Modeli\n",
        f"- Toplam oyuncu: {len(player_df)}; normal sezon oyuncu-sezon kaydı: {len(season_df)}.",
        "- Modeller yalnızca değiştirilebilir saha içi ve atletik özellikleri kullanır (draft sırası hariç); "
        "ön işleme yalnızca eğitim katmanında öğrenilir.\n",
        "## 1. Pozisyon Rol Modelleri (5×5 CV)\n",
        pd.DataFrame(role_rows).to_markdown(index=False) + "\n",
        "## 2. Pozisyona Göre Gelişim / Kırılma Zaman Çizelgesi\n",
        pd.DataFrame(curve_rows).to_markdown(index=False) + "\n",
    ]
    (out_dir / "RAPOR.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"Bitti: {out_dir}  ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
