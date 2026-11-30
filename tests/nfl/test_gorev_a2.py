def test_a2_main_smoke_runs_with_synthetic_data_and_writes_to_temp(nfl_data, monkeypatch):
    import nfl.gorev_a2 as gorev_a2
    from nfl.degerlendirme import cv_splits as original_cv_splits

    monkeypatch.setattr(gorev_a2, "ALGOS", ["Ridge"])
    monkeypatch.setattr(
        gorev_a2,
        "cv_splits",
        lambda strata, **kwargs: original_cv_splits(strata, n_splits=2, n_repeats=1),
    )

    original_bootstrap_ci = gorev_a2.bootstrap_ci
    def short_bootstrap(y, p, **kwargs):
        kwargs.pop("n_boot", None)
        return original_bootstrap_ci(y, p, n_boot=20, **kwargs)

    monkeypatch.setattr(
        gorev_a2,
        "bootstrap_ci",
        short_bootstrap,
    )

    gorev_a2.main()

    report = nfl_data["output_dir"] / "gorev_a2" / "RAPOR.md"
    assert report.is_file()
    assert report.parent.is_relative_to(nfl_data["output_dir"])
