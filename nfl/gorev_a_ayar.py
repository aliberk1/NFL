"""G4: Hyperparameter tuning robustness check for Task A via nested CV.

Main target: y_starter (start_rate >= 0.5) across the 4 tabular feature sets.
Outer CV: 5x5 repeated stratified CV (same splits & seed as Task A).
Inner CV: 3-fold stratified GridSearchCV / RandomizedSearchCV strictly on outer training folds.
CNN is excluded due to nested-CV computational cost.

Run from the repo root:
    python -m nfl.gorev_a_ayar           # full 5x5 nested CV
    python -m nfl.gorev_a_ayar --quick   # fast smoke run (1 repeat, 2 search iterations)
"""
import argparse
from collections import Counter
import json
import time
import warnings

import numpy as np
import pandas as pd

from . import grafikler as G
from .degerlendirme import (bootstrap_ci, compare_to_reference, cv_splits, friedman,
                            run_cv, summarize)
from .modeller import SEARCH_SPACES, SkModel, TunedSkModel
from .ozellikler import _attempt_frames, add_dummies, tabular_feature_sets, tracking_summary
from .veri import OUT, load_players

warnings.filterwarnings("ignore", category=RuntimeWarning)

MAIN = "y_starter"
SET_KEYS = {
    "Draft": "draft",
    "Combine": "combine",
    "Combine+Takip": "combine_trk",
    "Combine+Takip+Draft": "combine_trk_draft",
}
SET_ORDER = ["Draft", "Combine", "Combine+Takip", "Combine+Takip+Draft"]
ALGOS = ["LogReg", "RandomForest", "GradBoost", "SVM"]


def build_context():
    df = load_players()
    ct = _attempt_frames()
    df = add_dummies(df.merge(tracking_summary(ct), on="nfl_id", how="left"))
    return df, dict(X=df, y=df[MAIN].to_numpy())


def tuned_experiments(sets, param_log, inner_splits=3, n_iter=None, n_jobs=-1):
    """Build nested-CV tuned model factories for all 4 feature sets + Dummy baseline."""
    E = {"Draft | Dummy": lambda seed: SkModel("Dummy", sets["draft"], seed)}
    for label in SET_ORDER:
        cols = sets[SET_KEYS[label]]
        for algo in ALGOS:
            model_name = f"{label} | {algo}"

            def _make(seed, _a=algo, _c=cols, _m=model_name):
                def _on_fit(m, _idx):
                    rep, fold = divmod(m.seed, 100)
                    row = dict(
                        model=_m,
                        algo=_a,
                        repeat=rep,
                        fold=fold,
                        best_inner_auc=round(m.best_score_, 6),
                        params_json=json.dumps(m.best_params_, sort_keys=True),
                    )
                    for k, v in m.best_params_.items():
                        row[k] = "None" if v is None else str(v)
                    param_log.append(row)

                return TunedSkModel(
                    _a, _c, seed=seed, inner_splits=inner_splits,
                    n_iter=n_iter, n_jobs=n_jobs, on_fit=_on_fit,
                )

            E[model_name] = _make
    return E


def untuned_experiments(sets):
    """Build untuned baseline factories for the exact same (feature set, algo) pairs."""
    E = {"Draft | Dummy": lambda seed: SkModel("Dummy", sets["draft"], seed)}
    for label in SET_ORDER:
        cols = sets[SET_KEYS[label]]
        for algo in ALGOS:
            E[f"{label} | {algo}"] = lambda seed, _a=algo, _c=cols: SkModel(_a, _c, seed)
    return E


def best_per_set(summary):
    out = {}
    for s in SET_ORDER:
        ms = [m for m in summary.index if G.set_of(m) == s and "Dummy" not in m]
        if ms:
            out[s] = max(ms, key=lambda m: summary.loc[m, "auc_mean"])
    return out


def summarize_param_distributions(param_df):
    """Format per-model hyperparameter selection frequencies across outer folds."""
    rows = []
    if param_df.empty:
        return pd.DataFrame(columns=["model", "katman_sayisi", "secilen_ayarlar"])
    for model_name, grp in param_df.groupby("model", sort=False):
        n_folds = len(grp)
        algo = grp["algo"].iloc[0]
        param_names = [k.removeprefix("clf__") for k in SEARCH_SPACES[algo]]
        parts = []
        for p in param_names:
            if p not in grp.columns:
                continue
            counts = Counter(grp[p].dropna().tolist())
            top = ", ".join(f"{val} ({cnt}/{n_folds})" for val, cnt in counts.most_common())
            parts.append(f"`{p}`: {top}")
        rows.append(dict(
            model=model_name,
            katman_sayisi=n_folds,
            secilen_ayarlar="; ".join(parts),
        ))
    return pd.DataFrame(rows)


def build_comparison_table(tuned_summary, untuned_summary, ci):
    """Side-by-side table of tuned vs untuned outer-CV ROC-AUC."""
    models = [m for m in tuned_summary.index if "Dummy" not in m]
    rows = []
    for m in models:
        t_auc = tuned_summary.loc[m, "auc_mean"]
        t_std = tuned_summary.loc[m, "auc_std"]
        u_auc = untuned_summary.loc[m, "auc_mean"]
        u_std = untuned_summary.loc[m, "auc_std"]
        rows.append(dict(
            model=m,
            ayarsiz_auc=u_auc,
            ayarsiz_std=u_std,
            ayarli_auc=t_auc,
            ayarli_std=t_std,
            fark_auc=t_auc - u_auc,
            ayarli_ci=f"[{ci[m][0]:.3f}, {ci[m][1]:.3f}]",
        ))
    return pd.DataFrame(rows).set_index("model")


def md(df, **kw):
    return df.to_markdown(**kw)


def _format_search_spaces():
    lines = []
    for algo in ALGOS:
        grid = SEARCH_SPACES[algo]
        desc = ", ".join(f"`{k.removeprefix('clf__')}` ∈ {v}" for k, v in grid.items())
        lines.append(f"- **{algo}:** {desc}")
    return lines


def write_report(out, df, extra):
    comp = extra["comparison"]
    cmp_draft = extra["cmp_draft"]
    best = extra["best"]
    ref_draft = extra["ref_draft"]
    fr = extra["friedman"]
    param_summary = extra["param_summary"]

    best_all = best["Combine+Takip+Draft"]
    row_all = cmp_draft[cmp_draft["model"] == best_all].iloc[0]
    p_holm_all = float(row_all["p_holm"])
    diff_all = float(row_all["auc_diff_folds"])
    passed_h_g4 = (p_holm_all >= 0.05) or (diff_all <= 0.0)
    if passed_h_g4:
        verdict = (
            f"**Sonuç (H-G4 desteklenir):** En iyi ayarlı `Combine+Takip+Draft` modeli "
            f"(`{best_all}`) en iyi ayarlı `Draft` referansını (`{ref_draft}`) anlamlı biçimde "
            f"geçmemektedir (katman AUC farkı = {diff_all:+.4f}, düzeltilmiş t = "
            f"{row_all['t_corrected']:.3f}, Holm p = {p_holm_all:.4f})."
        )
    else:
        verdict = (
            f"**Sonuç (H-G4 reddedilir):** En iyi ayarlı `Combine+Takip+Draft` modeli "
            f"(`{best_all}`) en iyi ayarlı `Draft` referansını (`{ref_draft}`) anlamlı biçimde "
            f"geçmektedir (katman AUC farkı = {diff_all:+.4f}, düzeltilmiş t = "
            f"{row_all['t_corrected']:.3f}, Holm p = {p_holm_all:.4f})."
        )

    L = [
        "# G4: Hiperparametre araması ile dayanıklılık (iç içe CV)\n",
        "Bu dosya `nfl/gorev_a_ayar.py` tarafından otomatik üretilir; "
        "tablolardaki her sayı aynı çalıştırmanın çıktısıdır.\n",
        "## 1. Amaç ve ön kayıtlı hipotez (H-G4)\n",
        "- **Amaç:** Görev A'daki \"model ayarları aranmadı\" sınırını kaldırmak; hiperparametre "
        "araması yapıldığında da ana bulgunun (draft sırasının en güçlü öngörücü olduğu ve "
        "Combine/Takip bilgisinin anlamlı katkı yapmadığı) geçerli olup olmadığını sınamak.",
        "- **Ön kayıtlı hipotez (H-G4, `TASARIM.md`):** Ayar araması sonrası da "
        "`Combine+Takip+Draft`, en iyi ayarlı `Draft` modelini anlamlı biçimde geçmez "
        "(Holm p ≥ 0,05).",
        f"- {verdict}\n",
        "## 2. İç içe çapraz doğrulama protokolü ve sızıntı kontrolü\n",
        f"- **Veri ve hedef:** n = {len(df)} oyuncu, ana hedef `y_starter` (`start_rate ≥ 0.5`), "
        f"pozitif sayısı = {int(df[MAIN].sum())} (%{100 * df[MAIN].mean():.1f}).",
        f"- **Dış döngü:** Görev A ile aynı tabakalı 5-katlı × {extra['n_rep']} tekrar "
        f"({extra['n_folds']} dış test katmanı; `cv_splits`, `seed=42`, tabaka = `y_starter × draft_year`).",
        f"- **İç döngü:** Yalnızca dış eğitim katmanı içinde {extra['inner_splits']}-katlı tabakalı "
        f"çapraz doğrulama (`scoring=\"roc_auc\"`, arama stratejisi: {extra['search_mode']}).",
        "- **Sızıntı garantisi:** Tüm ön işleme (`SimpleImputer` + `StandardScaler`) arama "
        "borusunun (`Pipeline`) içinde yer alır. Dış test katmanı ne hiperparametre seçimine ne de "
        "ön işlemeye girer; `TunedSkModel.fit(ctx, tr)` yalnızca dış eğitim indekslerini (`tr`) görür.",
        "- **CNN kapsam dışı:** 1D-CNN, iç içe CV'de (dış katman × iç katman × ayar kombinasyonu) "
        "yüzlerce yeniden eğitim gerektirdiği için yüksek hesaplama maliyeti nedeniyle bu deneye "
        "dahil edilmemiştir.\n",
        "### Arama uzayları\n",
        *_format_search_spaces(),
        "",
        "## 3. Ayarlı ve ayarsız modellerin yan yana karşılaştırması\n",
        "Aşağıdaki tabloda tüm modeller aynı dış bölme kümesinde (ayarlı `TunedSkModel` ve ayarsız "
        "`SkModel`) karşılaştırılmıştır.\n",
        md(comp.round(4)) + "\n",
        "![Ayarlı vs ayarsız karşılaştırması](ayarli_vs_ayarsiz.png)\n",
        "![Özellik seti karşılaştırması (ayarlı)](ozellik_seti.png)\n",
        "![Tüm ayarlı modellerin katman AUC dağılımı](auc_kutu.png)\n",
        "## 4. İstatistiksel testler (Draft referansına karşı)\n",
        f"**Friedman testi** (Dummy hariç tüm ayarlı modeller, dış katman AUC'leri): "
        f"χ² = {fr[0]:.1f}, p = {fr[1]:.2e}\n",
        "Ortalama sıra (1 = en iyi), ilk 10:\n",
        md(fr[2].head(10).round(2).to_frame("ortalama_sıra")) + "\n",
        f"**Referans = en iyi ayarlı Draft modeli (`{ref_draft}`)**. "
        "Düzeltilmiş t-testi: Nadeau & Bengio (2003), Holm düzeltmeli. "
        "Bootstrap: OOF tahminlerinde eşli 2000 tekrar.\n",
        md(cmp_draft.drop(columns="reference").round(4), index=False) + "\n",
        "## 5. Seçilen hiperparametrelerin katmanlar arası dağılımı\n",
        "Her dış katmanda iç CV tarafından seçilen hiperparametre değerlerinin sıklığı "
        "(ayrıntılı katman kayıtları `secilen_ayarlar.csv` dosyasındadır):\n",
        md(param_summary, index=False) + "\n",
        "## 6. Sınırlar\n",
        "- Örnek boyutu küçüktür (n = %d); iç CV katmanlarında pozitif sayısı daha da azalır "
        "ve seçilen hiperparametrelerde katmanlar arası oynaklık görülebilir." % len(df),
        "- 1D-CNN hesaplama maliyeti nedeniyle dahil edilmemiştir.",
    ]
    (out / "RAPOR.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="G4: Görev A için iç içe CV hiperparametre araması.")
    ap.add_argument("--quick", action="store_true",
                    help="Hızlı duman çalıştırması (1 tekrar, 2 arama denemesi, n_jobs=1).")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--inner-splits", type=int, default=3)
    ap.add_argument("--n-iter", type=int, default=None,
                    help="İsteğe bağlı RandomizedSearchCV deneme sayısı (boşsa tam GridSearchCV).")
    ap.add_argument("--n-jobs", type=int, default=-1)
    args = ap.parse_args(argv)

    n_rep = 1 if args.quick else args.repeats
    n_iter = 2 if (args.quick and args.n_iter is None) else args.n_iter
    n_jobs = 1 if args.quick else args.n_jobs
    out = OUT / ("gorev_a_ayar_quick" if args.quick else "gorev_a_ayar")
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    df, ctx = build_context()
    sets = tabular_feature_sets(df)
    y = ctx["y"]
    cohort = df["draft_year"].to_numpy()
    splits = cv_splits(y * 10000 + cohort, n_splits=5, n_repeats=n_rep)

    param_log = []
    tuned_E = tuned_experiments(
        sets, param_log, inner_splits=args.inner_splits, n_iter=n_iter, n_jobs=n_jobs)
    untuned_E = untuned_experiments(sets)

    print(f"== G4 Ayarlı (iç içe CV): {int(y.sum())} pozitif; "
          f"{len(tuned_E)} model × {len(splits)} dış katman", flush=True)
    tuned_fold_df, tuned_oof = run_cv(tuned_E, ctx, splits)
    tuned_summary = summarize(tuned_fold_df)

    print(f"\n== G4 Ayarsız (karşılaştırma tabanı): {len(untuned_E)} model × {len(splits)} katman",
          flush=True)
    untuned_fold_df, _ = run_cv(untuned_E, ctx, splits)
    untuned_summary = summarize(untuned_fold_df)

    # Save raw CSV artifacts
    tuned_fold_df.to_csv(out / "katman_metrikleri.csv", index=False)
    untuned_fold_df.to_csv(out / "katman_metrikleri_ayarsiz.csv", index=False)
    tuned_summary.round(4).to_csv(out / "ozet.csv")
    pred = pd.DataFrame({m: np.nanmean(p, axis=0) for m, p in tuned_oof.items()})
    pred.insert(0, "nfl_id", df["nfl_id"])
    pred.insert(1, MAIN, y)
    pred.to_csv(out / "oof_tahminler.csv", index=False)

    param_df = pd.DataFrame(param_log)
    param_df.to_csv(out / "secilen_ayarlar.csv", index=False)
    param_summary = summarize_param_distributions(param_df)

    # Statistical comparisons
    ci = {m: bootstrap_ci(y, np.nanmean(tuned_oof[m], axis=0)) for m in tuned_oof}
    comparison = build_comparison_table(tuned_summary, untuned_summary, ci)
    comparison.round(4).to_csv(out / "karsilastirma.csv")

    best = best_per_set(tuned_summary)
    ref_draft = best["Draft"]
    cmp_draft = compare_to_reference(tuned_fold_df, tuned_oof, y, ref_draft)
    cmp_draft.to_csv(out / "test_draft_referans.csv", index=False)
    non_dummy = [m for m in tuned_summary.index if "Dummy" not in m]
    fr = friedman(tuned_fold_df, non_dummy) if len(non_dummy) > 2 else (0.0, 1.0, pd.Series(dtype=float))

    # Figures
    G.feature_set_comparison(
        [(k, best[k], tuned_summary.loc[best[k], "auc_mean"], *ci[best[k]])
         for k in reversed(SET_ORDER) if k in best],
        out / "ozellik_seti.png",
    )
    G.auc_box(tuned_fold_df[~tuned_fold_df.model.str.contains("Dummy")], out / "auc_kutu.png")
    G.tuned_vs_untuned(comparison, out / "ayarli_vs_ayarsiz.png")

    search_mode = (f"RandomizedSearchCV (n_iter={n_iter})"
                   if n_iter is not None else "GridSearchCV (tam ızgara)")
    write_report(out, df, dict(
        n_rep=n_rep,
        n_folds=len(splits),
        inner_splits=args.inner_splits,
        search_mode=search_mode,
        comparison=comparison,
        cmp_draft=cmp_draft,
        best=best,
        ref_draft=ref_draft,
        friedman=fr,
        param_summary=param_summary,
    ))

    (out / "calisma.json").write_text(
        json.dumps(dict(
            n_players=int(len(df)),
            positives=int(y.sum()),
            quick=args.quick,
            n_repeats=n_rep,
            inner_splits=args.inner_splits,
            n_iter=n_iter,
            n_folds=len(splits),
            ref_draft=ref_draft,
            best_combine_trk_draft=best["Combine+Takip+Draft"],
            seconds=round(time.time() - t0, 2),
        ), indent=2),
        encoding="utf-8",
    )
    print(comparison[["ayarsiz_auc", "ayarli_auc", "fark_auc"]].round(3).to_string())
    print(f"Bitti: {out}  ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
