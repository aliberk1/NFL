import json

import numpy as np
import pandas as pd
import pytest

from nfl import modeller


def test_tuned_sk_model_has_no_test_leakage():
    rng = np.random.default_rng(123)
    n_train, n_test = 36, 12
    x_tr = rng.normal(loc=0.0, scale=1.0, size=(n_train, 2))
    y_tr = (x_tr[:, 0] + 0.5 * rng.normal(size=n_train) > 0).astype(int)
    x_te = rng.normal(loc=0.0, scale=1.0, size=(n_test, 2))
    y_te = (x_te[:, 0] > 0).astype(int)

    tr_idx = np.arange(n_train)
    te_idx = np.arange(n_train, n_train + n_test)

    df_clean = pd.DataFrame(np.vstack([x_tr, x_te]), columns=["f1", "f2"])
    ctx_clean = {"X": df_clean, "y": np.concatenate([y_tr, y_te])}

    df_poison = df_clean.copy()
    df_poison.iloc[te_idx, 0] = 1e9
    df_poison.iloc[te_idx, 1] = np.nan
    y_poison = ctx_clean["y"].copy()
    y_poison[te_idx] = 1 - y_poison[te_idx]
    ctx_poison = {"X": df_poison, "y": y_poison}

    m_clean = modeller.TunedSkModel(
        "LogReg", ["f1", "f2"], seed=7, inner_splits=3, n_jobs=1
    ).fit(ctx_clean, tr_idx)
    m_poison = modeller.TunedSkModel(
        "LogReg", ["f1", "f2"], seed=7, inner_splits=3, n_jobs=1
    ).fit(ctx_poison, tr_idx)

    assert m_clean.best_params_ == m_poison.best_params_
    assert m_clean.best_score_ == pytest.approx(m_poison.best_score_)
    np.testing.assert_allclose(
        m_clean.pipe.named_steps["imputer"].statistics_,
        m_poison.pipe.named_steps["imputer"].statistics_,
    )
    np.testing.assert_allclose(
        m_clean.pipe.named_steps["imputer"].statistics_,
        np.nanmedian(x_tr, axis=0),
    )
    np.testing.assert_allclose(
        m_clean.predict(ctx_clean, tr_idx),
        m_poison.predict(ctx_poison, tr_idx),
    )


@pytest.mark.parametrize("algo,n_iter", [
    ("LogReg", None),
    ("RandomForest", 2),
    ("GradBoost", 2),
    ("SVM", 2),
])
def test_tuned_sk_model_supports_all_search_spaces(algo, n_iter):
    rng = np.random.default_rng(42)
    n = 36
    X = pd.DataFrame({"f1": rng.normal(size=n), "f2": rng.normal(size=n)})
    y = (X["f1"].to_numpy() + 0.3 * rng.normal(size=n) > 0).astype(int)
    ctx = {"X": X, "y": y}

    seen = []
    model = modeller.TunedSkModel(
        algo, ["f1", "f2"], seed=5, inner_splits=2, n_iter=n_iter, n_jobs=1,
        on_fit=lambda m, idx: seen.append((m.best_params_, len(idx))),
    ).fit(ctx, np.arange(n))
    preds = model.predict(ctx, np.arange(n))

    assert preds.shape == (n,)
    assert np.all((preds >= 0) & (preds <= 1))
    expected_keys = {k.removeprefix("clf__") for k in modeller.SEARCH_SPACES[algo]}
    assert set(model.best_params_) == expected_keys
    assert len(seen) == 1 and seen[0][1] == n


def test_gorev_a_ayar_smoke_runs_with_synthetic_data_and_writes_to_temp(nfl_data, monkeypatch):
    import nfl.gorev_a_ayar as gorev_a_ayar
    from nfl.degerlendirme import cv_splits as original_cv_splits

    cv_options = {}

    def fast_cv(strata, **kwargs):
        cv_options.update(kwargs)
        return original_cv_splits(strata, n_splits=2, n_repeats=1)

    monkeypatch.setattr(gorev_a_ayar, "ALGOS", ["LogReg"])
    monkeypatch.setattr(gorev_a_ayar, "cv_splits", fast_cv)

    original_bootstrap_ci = gorev_a_ayar.bootstrap_ci

    def short_bootstrap(y, p, **kwargs):
        kwargs.pop("n_boot", None)
        return original_bootstrap_ci(y, p, n_boot=20, **kwargs)

    monkeypatch.setattr(gorev_a_ayar, "bootstrap_ci", short_bootstrap)

    gorev_a_ayar.main(["--quick", "--inner-splits", "2"])

    out_dir = nfl_data["output_dir"] / "gorev_a_ayar_quick"
    report = out_dir / "RAPOR.md"
    assert report.is_file()
    assert out_dir.is_relative_to(nfl_data["output_dir"])
    assert cv_options["n_repeats"] == 1

    for filename in [
        "ozet.csv",
        "karsilastirma.csv",
        "secilen_ayarlar.csv",
        "test_draft_referans.csv",
        "oof_tahminler.csv",
        "ozellik_seti.png",
        "auc_kutu.png",
        "ayarli_vs_ayarsiz.png",
        "calisma.json",
    ]:
        assert (out_dir / filename).is_file(), f"Missing output: {filename}"

    report_text = report.read_text(encoding="utf-8")
    assert "H-G4" in report_text
    assert "Ayarlı ve ayarsız" in report_text
    assert "Seçilen hiperparametrelerin katmanlar arası dağılımı" in report_text

    run_summary = json.loads((out_dir / "calisma.json").read_text(encoding="utf-8"))
    assert run_summary["quick"] is True
    assert run_summary["inner_splits"] == 2
