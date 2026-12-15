def test_gelisim_training_smoke_on_synthetic_data(nfl_data):
    from nfl import gelisim

    gelisim.main(["--quick"])
    out_dir = nfl_data["output_dir"] / "gelisim_quick"
    assert out_dir.is_relative_to(nfl_data["output_dir"])
    assert (out_dir / "gelisim_modeli.json").is_file()
    assert (out_dir / "oyuncu_sezon_metrikleri.csv").is_file()
    assert (out_dir / "oyuncu_combine_takip.csv").is_file()
    assert (out_dir / "oyuncu_gelisim_ozeti.csv").is_file()
    assert (out_dir / "manifest.json").is_file()
    assert (out_dir / "RAPOR.md").is_file()
