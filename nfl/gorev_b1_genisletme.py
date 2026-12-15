"""G7: B1 extension — position-level analysis, position-specific rookie features, and year 2 -> year 3.

Design & pre-registration: nfl/TASARIM.md (G7 section).
Uses extended `sezon.play_season_stats()` without modifying any existing B1 columns or results.

Run from the repo root:
    python -m nfl.gorev_b1_genisletme           # full run (5x5 CV)
    python -m nfl.gorev_b1_genisletme --quick   # fast smoke run
"""
import argparse
import json
import time
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import gorev_b1 as B1
from . import grafikler as G
from . import veri
from .degerlendirme import (bootstrap_ci, corrected_ttest, cv_splits, holm,
                            paired_bootstrap_diff, run_cv, summarize)
from .modeller import SkModel
from .ozellikler import _attempt_frames, add_dummies, tabular_feature_sets, tracking_summary
from .sezon import POS_ROOKIE_EXTRA, ROOKIE_COLS, season_table
from .veri import load_players

warnings.filterwarnings("ignore", category=RuntimeWarning)

TARGET_POSITIONS = ["OL", "DB", "WR", "DL"]
POS_EXTRA_MAP = {
    "OL": ["pressure_rate", "peak_pressure_prob_mean"],
    "WR": ["separation_mean", "targets_per_route"],
    "TE": ["separation_mean", "targets_per_route"],
    "DL": ["get_off_mean", "time_to_pressure_mean"],
    "DB": [],
}
ALL_SEASON_COLS = ROOKIE_COLS + POS_ROOKIE_EXTRA
COUNT_ZERO_COLS = [
    "snaps", "games", "targets", "routes", "rec_yards", "rush_yards",
    "sacks", "tackles", "trk_plays", "snaps_per_game",
]


def _attach_season(base_df, st, source_season_col, prefix, target_season_col, target_col):
    """Join source-season stats and compute next-season top-25% target."""
    df = base_df.copy()
    src = st[["nfl_id", "season"] + ALL_SEASON_COLS].rename(
        columns={c: f"{prefix}{c}" for c in ALL_SEASON_COLS}
    )
    df = df.merge(
        src, left_on=["nfl_id", source_season_col], right_on=["nfl_id", "season"], how="left"
    ).drop(columns=["season"])
    for c in COUNT_ZERO_COLS:
        df[f"{prefix}{c}"] = df[f"{prefix}{c}"].fillna(0.0)

    nxt = st[["nfl_id", "season", "snaps"]].rename(columns={"snaps": "_tgt_snaps"})
    df = df.merge(
        nxt, left_on=["nfl_id", target_season_col], right_on=["nfl_id", "season"], how="left"
    ).drop(columns=["season"])
    df["_tgt_snaps"] = df["_tgt_snaps"].fillna(0.0)
    pct = df.groupby(["draft_year", "position_group"])["_tgt_snaps"].rank(pct=True, method="max")
    df[target_col] = (
        (pct > 1.0 - B1.TOP_SHARE) & (df["_tgt_snaps"] > 0) & (df["position_group"] != "OTHER")
    ).astype(int)
    return df.drop(columns=["_tgt_snaps"])


def build_datasets():
    """Build rookie->year2 (2023+2024) and year2->year3 (2023) player tables."""
    players = load_players()
    players = add_dummies(players.merge(tracking_summary(_attempt_frames()), on="nfl_id", how="left"))
    st = season_table()

    # 1. Rookie -> Year 2 (2023 and 2024 classes)
    rk_base = players[players["draft_year"] < 2025].copy().reset_index(drop=True)
    rk_base["src_season"] = rk_base["draft_year"]
    rk_base["tgt_season"] = rk_base["draft_year"] + 1
    df_rk = _attach_season(rk_base, st, "src_season", "rk_", "tgt_season", "y_next_top")

    # 2. Year 2 -> Year 3 (2023 class: 2024 -> 2025)
    y2_base = players[players["draft_year"] == 2023].copy().reset_index(drop=True)
    y2_base["src_season"] = 2024
    y2_base["tgt_season"] = 2025
    df_y2 = _attach_season(y2_base, st, "src_season", "s2_", "tgt_season", "y_s3_top")
    return df_rk, df_y2


def _safe_splits(y, strata, max_splits=5, n_repeats=5):
    """Choose largest valid stratified fold count for small position subgroups."""
    min_cls = int(min((y == 0).sum(), (y == 1).sum()))
    if min_cls < 2:
        return None
    n_splits = min(max_splits, min_cls)
    # Use cohort x y strata only if every stratum has >= n_splits members.
    vc = pd.Series(strata).value_counts()
    use_strata = strata if int(vc.min()) >= n_splits else y
    return cv_splits(use_strata, n_splits=n_splits, n_repeats=n_repeats)


def run_position_analysis(df_rk, n_repeats=5, min_pos=15, n_boot=2000):
    """Position-level Draft vs Draft+Çaylak (+ position-specific features) with CI & Holm."""
    base_sets = tabular_feature_sets(df_rk)
    draft_cols = base_sets["draft"]
    rk_base_cols = [f"rk_{c}" for c in ROOKIE_COLS]

    rows = []
    for pg in TARGET_POSITIONS:
        sub = df_rk[df_rk["position_group"] == pg].reset_index(drop=True)
        y = sub["y_next_top"].to_numpy(dtype=int)
        n_pos = int(y.sum())
        if len(sub) < 6 or n_pos < min_pos or (len(sub) - n_pos) < 2:
            continue
        splits = _safe_splits(y, y * 10000 + sub["draft_year"].to_numpy(),
                              max_splits=5, n_repeats=n_repeats)
        if splits is None:
            continue

        pos_extra = [f"rk_{c}" for c in POS_EXTRA_MAP.get(pg, []) if f"rk_{c}" in sub.columns]
        rk_pos_cols = list(dict.fromkeys(rk_base_cols + pos_extra))

        ctx = dict(X=sub, y=y)
        E = {
            "Draft | LogReg": lambda s: SkModel("LogReg", draft_cols, s),
            "Draft | GradBoost": lambda s: SkModel("GradBoost", draft_cols, s),
            "Draft+Çaylak | LogReg": lambda s: SkModel("LogReg", draft_cols + rk_base_cols, s),
            "Draft+Çaylak | GradBoost": lambda s: SkModel("GradBoost", draft_cols + rk_base_cols, s),
            "Draft+Çaylak+Poz | LogReg": lambda s: SkModel("LogReg", draft_cols + rk_pos_cols, s),
            "Draft+Çaylak+Poz | GradBoost": lambda s: SkModel("GradBoost", draft_cols + rk_pos_cols, s),
        }
        fold_df, oof = run_cv(E, ctx, splits, log=lambda *_: None)
        summ = summarize(fold_df)

        def _best(prefix):
            ms = [m for m in summ.index if m.startswith(prefix + " |")]
            return max(ms, key=lambda m: summ.loc[m, "auc_mean"])

        m_d = _best("Draft")
        m_dc = _best("Draft+Çaylak")
        m_dcp = _best("Draft+Çaylak+Poz")

        p_d = np.nanmean(oof[m_d], axis=0)
        p_dc = np.nanmean(oof[m_dc], axis=0)
        p_dcp = np.nanmean(oof[m_dcp], axis=0)

        d_lo, d_hi = bootstrap_ci(y, p_d, n_boot=n_boot)
        dc_lo, dc_hi = bootstrap_ci(y, p_dc, n_boot=n_boot)
        dcp_lo, dcp_hi = bootstrap_ci(y, p_dcp, n_boot=n_boot)
        diff_dc, diff_dc_lo, diff_dc_hi, p_boot_dc = paired_bootstrap_diff(y, p_dc, p_d, n_boot=n_boot)
        diff_dcp, diff_dcp_lo, diff_dcp_hi, p_boot_dcp = paired_bootstrap_diff(y, p_dcp, p_d, n_boot=n_boot)

        wide = fold_df.pivot_table(index=["repeat", "fold"], columns="model", values="auc")
        n_tr, n_te = fold_df["n_train"].mean(), fold_df["n_test"].mean()
        t_dc, p_t_dc = corrected_ttest(wide[m_dc], wide[m_d], n_tr, n_te)
        t_dcp, p_t_dcp = corrected_ttest(wide[m_dcp], wide[m_d], n_tr, n_te)

        rows.append(dict(
            pozisyon=pg,
            n=len(sub),
            pozitif=n_pos,
            draft_model=m_d,
            draft_auc=float(summ.loc[m_d, "auc_mean"]),
            draft_ci=f"[{d_lo:.3f}, {d_hi:.3f}]",
            draft_caylak_model=m_dc,
            draft_caylak_auc=float(summ.loc[m_dc, "auc_mean"]),
            draft_caylak_ci=f"[{dc_lo:.3f}, {dc_hi:.3f}]",
            fark_caylak=float((wide[m_dc] - wide[m_d]).mean()),
            fark_caylak_oof=float(diff_dc),
            fark_caylak_ci=f"[{diff_dc_lo:+.3f}, {diff_dc_hi:+.3f}]",
            p_t_caylak=float(p_t_dc),
            p_boot_caylak=float(p_boot_dc),
            draft_poz_model=m_dcp,
            draft_poz_auc=float(summ.loc[m_dcp, "auc_mean"]),
            draft_poz_ci=f"[{dcp_lo:.3f}, {dcp_hi:.3f}]",
            fark_poz=float((wide[m_dcp] - wide[m_d]).mean()),
            fark_poz_oof=float(diff_dcp),
            fark_poz_ci=f"[{diff_dcp_lo:+.3f}, {diff_dcp_hi:+.3f}]",
            p_t_poz=float(p_t_dcp),
            p_boot_poz=float(p_boot_dcp),
            ek_ozellikler=", ".join(POS_EXTRA_MAP.get(pg, [])) or "—",
        ))

    pos_df = pd.DataFrame(rows)
    if not pos_df.empty:
        pos_df["p_holm_caylak"] = holm(pos_df["p_t_caylak"])
        pos_df["p_holm_poz"] = holm(pos_df["p_t_poz"])
    return pos_df


def run_second_season_analysis(df_rk, df_y2, n_repeats=5, n_boot=2000):
    """Compare 2023 class rookie->year2 (2023->2024) vs year2->year3 (2024->2025)."""
    df_rk_2023 = df_rk[df_rk["draft_year"] == 2023].reset_index(drop=True)
    pos_dummies = [f"pos_{g}" for g in ["OL", "DL", "LB", "DB", "WR", "TE"]]
    draft_cols = tabular_feature_sets(df_rk_2023)["draft"] + pos_dummies

    rows = []
    for label, df_sub, prefix, target_col in [
        ("Çaylak → 2. sezon (2023 → 2024)", df_rk_2023, "rk_", "y_next_top"),
        ("2. sezon → 3. sezon (2024 → 2025)", df_y2, "s2_", "y_s3_top"),
    ]:
        y = df_sub[target_col].to_numpy(dtype=int)
        splits = _safe_splits(y, y, max_splits=5, n_repeats=n_repeats)
        if splits is None:
            continue
        season_cols = [f"{prefix}{c}" for c in ALL_SEASON_COLS if f"{prefix}{c}" in df_sub.columns] + pos_dummies
        ctx = dict(X=df_sub, y=y)
        E = {
            "Draft | LogReg": lambda s: SkModel("LogReg", draft_cols, s),
            "Draft | GradBoost": lambda s: SkModel("GradBoost", draft_cols, s),
            "Sezon | LogReg": lambda s: SkModel("LogReg", season_cols, s),
            "Sezon | GradBoost": lambda s: SkModel("GradBoost", season_cols, s),
            "Draft+Sezon | LogReg": lambda s: SkModel("LogReg", draft_cols + season_cols, s),
            "Draft+Sezon | GradBoost": lambda s: SkModel("GradBoost", draft_cols + season_cols, s),
        }
        fold_df, oof = run_cv(E, ctx, splits, log=lambda *_: None)
        summ = summarize(fold_df)

        def _best(pfx):
            ms = [m for m in summ.index if m.startswith(pfx + " |")]
            return max(ms, key=lambda m: summ.loc[m, "auc_mean"])

        m_d = _best("Draft")
        m_s = _best("Sezon")
        m_ds = _best("Draft+Sezon")
        p_d = np.nanmean(oof[m_d], axis=0)
        p_s = np.nanmean(oof[m_s], axis=0)
        p_ds = np.nanmean(oof[m_ds], axis=0)

        d_lo, d_hi = bootstrap_ci(y, p_d, n_boot=n_boot)
        s_lo, s_hi = bootstrap_ci(y, p_s, n_boot=n_boot)
        ds_lo, ds_hi = bootstrap_ci(y, p_ds, n_boot=n_boot)
        diff_oof, diff_lo, diff_hi, p_boot = paired_bootstrap_diff(y, p_ds, p_d, n_boot=n_boot)

        wide = fold_df.pivot_table(index=["repeat", "fold"], columns="model", values="auc")
        t_stat, p_t = corrected_ttest(wide[m_ds], wide[m_d],
                                      fold_df["n_train"].mean(), fold_df["n_test"].mean())
        rows.append(dict(
            gecis=label,
            n=len(df_sub),
            pozitif=int(y.sum()),
            draft_auc=float(summ.loc[m_d, "auc_mean"]),
            draft_ci=f"[{d_lo:.3f}, {d_hi:.3f}]",
            sezon_auc=float(summ.loc[m_s, "auc_mean"]),
            sezon_ci=f"[{s_lo:.3f}, {s_hi:.3f}]",
            draft_sezon_auc=float(summ.loc[m_ds, "auc_mean"]),
            draft_sezon_ci=f"[{ds_lo:.3f}, {ds_hi:.3f}]",
            fark_folds=float((wide[m_ds] - wide[m_d]).mean()),
            fark_oof=float(diff_oof),
            fark_ci=f"[{diff_lo:+.3f}, {diff_hi:+.3f}]",
            t_corrected=float(t_stat),
            p_corrected_t=float(p_t),
            p_bootstrap=float(p_boot),
        ))
    return pd.DataFrame(rows)


# --------------------------------------------------------------- figures ----

def plot_position_comparison(pos_df, path):
    if pos_df.empty:
        return
    x = np.arange(len(pos_df))
    w = 0.26
    fig, ax = plt.subplots(figsize=(6.8, 3.6))
    ax.bar(x - w, pos_df["draft_auc"], width=w, color=G.SET_COLORS["Draft"], label="Draft")
    ax.bar(x, pos_df["draft_caylak_auc"], width=w, color=G.SET_COLORS["Combine+Takip+Draft"],
           label="Draft+Çaylak")
    ax.bar(x + w, pos_df["draft_poz_auc"], width=w, color=G.SET_COLORS["Combine+Takip"],
           label="Draft+Çaylak+Poz.Öz.")
    ax.axhline(0.5, color=G.NEUTRAL, lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{r.pozisyon}\n(n={r.n}, +{r.pozitif})" for r in pos_df.itertuples(index=False)],
                       fontsize=8)
    ax.set_ylim(0.35, 1.02)
    ax.set_ylabel("ROC-AUC (katman ortalaması)")
    ax.set_title("Pozisyon bazında Draft vs Draft+Çaylak (+ pozisyona özgü özellikler)")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def plot_second_season(y2_df, path):
    if y2_df.empty:
        return
    x = np.arange(len(y2_df))
    w = 0.26
    fig, ax = plt.subplots(figsize=(6.2, 3.4))
    ax.bar(x - w, y2_df["draft_auc"], width=w, color=G.SET_COLORS["Draft"], label="Draft")
    ax.bar(x, y2_df["sezon_auc"], width=w, color=G.SET_COLORS["Combine+Takip"], label="Yalnız önceki sezon")
    ax.bar(x + w, y2_df["draft_sezon_auc"], width=w, color=G.SET_COLORS["Combine+Takip+Draft"],
           label="Draft + önceki sezon")
    ax.axhline(0.5, color=G.NEUTRAL, lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels(y2_df["gecis"], fontsize=8.5)
    ax.set_ylim(0.35, 1.02)
    ax.set_ylabel("ROC-AUC (2023 sınıfı)")
    ax.set_title("Bilgi zamanla artıyor mu? (2023 sınıfı: 1→2. sezon vs 2→3. sezon)")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


# ------------------------------------------------------------------ main ----

def write_report(out_dir, pos_df, y2_df, extra):
    def md(df, **kw):
        return df.to_markdown(**kw)

    if not pos_df.empty and ((pos_df["fark_poz"] > 0) & (pos_df["p_holm_poz"] < 0.05)).any():
        h_g7a = "DESTEKLENDİ"
    else:
        h_g7a = "DESTEKLENMEDİ (anlamlı fark gösterilemedi; küçük örneklem nedeniyle etki yok demek değildir)"

    if len(y2_df) == 2 and y2_df.iloc[1]["fark_folds"] > y2_df.iloc[0]["fark_folds"]:
        h_g7b = (f"YÖN POZİTİF (2→3. sezon katkısı = {y2_df.iloc[1]['fark_folds']:+.3f} vs "
                 f"1→2. sezon = {y2_df.iloc[0]['fark_folds']:+.3f}; 2→3. sezon p = "
                 f"{y2_df.iloc[1]['p_corrected_t']:.3f})")
    else:
        h_g7b = "DESTEKLENMEDİ"

    pos_view_cols = [
        "pozisyon", "n", "pozitif", "draft_auc", "draft_ci",
        "draft_caylak_auc", "draft_caylak_ci", "fark_caylak", "p_holm_caylak",
        "draft_poz_auc", "draft_poz_ci", "fark_poz", "p_holm_poz", "ek_ozellikler",
    ]
    L = [
        "# G7: B1 genişletme — pozisyon bazında ve ikinci sezon analizi\n",
        "Bu dosya `nfl/gorev_b1_genisletme.py` tarafından otomatik üretilir; ön kayıt: `nfl/TASARIM.md` (G7).\n",
        "## 1. Amaç ve B1 regresyon garantisi\n",
        "- B1'de tüm oyuncular birlikte incelendiğinde çaylak sezonunun katkısı küçük ve önceden "
        "belirlenen ölçüte göre anlamsız çıkmıştı (+0,028 AUC, p = 0,076).",
        "- `nfl/sezon.py` içindeki `play_season_stats` pozisyona özgü yeni sütunlarla genişletildi "
        "(`peak_pressure_prob_mean`, `separation_mean`, `get_off_mean`, `time_to_pressure_mean`), "
        "ancak mevcut `ROOKIE_COLS` ve B1 sonuçları birebir korundu.\n",
        "## 2. Pozisyon bazında analiz (OL, DB, WR, DL — bootstrap %95 GA ve Holm)\n",
        f"En az {extra['min_pos']} pozitif örneğe sahip pozisyon grupları ayrı değerlendirildi "
        f"(5-katlı × {extra['n_repeats']} tekrar CV; çoklu test düzeltmesi pozisyonlar arası Holm):\n",
        (md(pos_df[pos_view_cols].round(3), index=False) if not pos_df.empty else "_Yeterli örnek yok._") + "\n",
        "![Pozisyon karşılaştırması](pozisyon_karsilastirma.png)\n",
        "## 3. İkinci sezon → üçüncü sezon analizi (2023 sınıfı)\n",
        "Aynı 2023 draft sınıfında 2024 verisiyle 2025'i tahmin etmek (`2024 → 2025`), çaylak "
        "verisiyle 2024'ü tahmin etmekle (`2023 → 2024`) karşılaştırıldı:\n",
        (md(y2_df.round(3), index=False) if not y2_df.empty else "_Yeterli örnek yok._") + "\n",
        "![İkinci sezon analizi](ikinci_sezon.png)\n",
        "## 4. Ön kayıtlı hipotez sonuçları\n",
        f"- **H-G7a (Pozisyon katkısı):** {h_g7a}",
        f"- **H-G7b (İkinci sezon katkısı):** {h_g7b}\n",
        "## 5. Sınırlar\n",
        "- Pozisyon alt gruplarında ve tek sınıflı (2023) ikinci sezon analizinde örneklem boyutu "
        "küçüktür; bu nedenle güven aralıkları geniştir ve istatistiksel olarak anlamsız sonuçlar "
        "\"etki yoktur\" biçiminde değil, \"bu örneklemde anlamlı fark saptanamadı\" biçiminde okunmalıdır.",
    ]
    (out_dir / "RAPOR.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="G7: B1 pozisyon bazında ve ikinci sezon analizi.")
    ap.add_argument("--quick", action="store_true", help="Hızlı duman çalıştırması.")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--min-pos", type=int, default=15)
    args = ap.parse_args(argv)

    n_repeats = 1 if args.quick else args.repeats
    n_boot = 40 if args.quick else 2000
    min_pos = 2 if args.quick else args.min_pos
    out_dir = veri.OUT / ("gorev_b1_genisletme_quick" if args.quick else "gorev_b1_genisletme")
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    df_rk, df_y2 = build_datasets()
    pos_df = run_position_analysis(df_rk, n_repeats=n_repeats, min_pos=min_pos, n_boot=n_boot)
    y2_df = run_second_season_analysis(df_rk, df_y2, n_repeats=n_repeats, n_boot=n_boot)

    pos_df.round(4).to_csv(out_dir / "pozisyon_tablosu.csv", index=False)
    y2_df.round(4).to_csv(out_dir / "ikinci_sezon.csv", index=False)
    plot_position_comparison(pos_df, out_dir / "pozisyon_karsilastirma.png")
    plot_second_season(y2_df, out_dir / "ikinci_sezon.png")

    write_report(out_dir, pos_df, y2_df, dict(n_repeats=n_repeats, min_pos=min_pos))
    (out_dir / "calisma.json").write_text(
        json.dumps(dict(
            n_rookie_pool=int(len(df_rk)),
            n_y2_pool=int(len(df_y2)),
            positions_evaluated=pos_df["pozisyon"].tolist() if not pos_df.empty else [],
            quick=args.quick,
            n_repeats=n_repeats,
            min_pos=min_pos,
            seconds=round(time.time() - t0, 2),
        ), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Bitti: {out_dir}  ({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
