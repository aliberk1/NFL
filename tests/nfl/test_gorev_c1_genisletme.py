import json

import numpy as np
import pytest
import torch

from nfl import gorev_c1 as C1
from nfl import gorev_c1_genisletme as G5


@pytest.mark.parametrize("arch", ["1D-CNN", "GRU", "LSTM", "TCN-ResNet", "Transformer"])
def test_all_sequence_architectures_forward_shape(arch):
    torch.manual_seed(0)
    net = G5.ARCH_REGISTRY[arch](c_in=6, n_cls=4)
    x = torch.randn(5, 35, 6)
    m = torch.ones(5, 35)
    m[0, 20:] = 0
    m[1, 10:] = 0

    logits = net(x, m)

    assert logits.shape == (5, 4)
    assert torch.isfinite(logits).all()


def test_augment_batch_perturbs_without_lateral_mirroring():
    rng = np.random.default_rng(7)
    x = np.zeros((16, 35, 6), dtype=np.float32)
    # Strictly positive lateral displacement (+y = inside); must NOT be mirrored.
    t = np.linspace(0.5, 5.0, 35, dtype=np.float32)
    x[:, :, 0] = t
    x[:, :, 1] = 3.0 + t
    m = np.ones((16, 35), dtype=np.float32)

    aug_x, aug_m = G5.augment_batch(x, m, rng, noise_std=0.03, scale_range=(0.9, 1.1))

    assert aug_x.shape == x.shape
    assert aug_m.shape == m.shape
    assert not np.allclose(aug_x, x)
    # Every valid frame must keep positive dy (no lateral sign flip).
    valid = aug_m.astype(bool)
    assert np.all(aug_x[:, :, 1][valid] > 0.0)


def test_route_seq_model_standardises_strictly_from_training_indices(monkeypatch):
    monkeypatch.setattr(G5, "DEVICE", torch.device("cpu"))
    rng = np.random.default_rng(11)
    n_train, n_test = 24, 8
    seq = rng.normal(0.0, 1.0, size=(n_train + n_test, 35, 6)).astype(np.float32)
    mask = np.ones((n_train + n_test, 35), dtype=np.float32)
    y = np.tile(np.arange(4), (n_train + n_test) // 4).astype(np.int64)
    tr_idx = np.arange(n_train)
    te_idx = np.arange(n_train, n_train + n_test)

    ctx_clean = dict(seq=seq.copy(), mask=mask, y=y.copy(), n_cls=4)
    seq_poison = seq.copy()
    seq_poison[te_idx] = 1e6
    y_poison = y.copy()
    y_poison[te_idx] = (y_poison[te_idx] + 1) % 4
    ctx_poison = dict(seq=seq_poison, mask=mask, y=y_poison, n_cls=4)

    m1 = G5.RouteSeqModel("GRU", seed=3, epochs=2, batch=8).fit(ctx_clean, tr_idx)
    m2 = G5.RouteSeqModel("GRU", seed=3, epochs=2, batch=8).fit(ctx_poison, tr_idx)

    np.testing.assert_allclose(m1.mu_, m2.mu_)
    np.testing.assert_allclose(m1.sd_, m2.sd_)
    np.testing.assert_array_equal(m1.predict(ctx_clean, tr_idx), m2.predict(ctx_poison, tr_idx))


def test_window_slicing_and_error_analysis_helpers():
    seq = np.zeros((6, 35, 6), dtype=np.float32)
    mask = np.ones((6, 35), dtype=np.float32)
    w_seq, w_mask = G5.slice_window(seq, mask, 10)
    assert w_seq.shape == (6, 10, 6)
    assert w_mask.shape == (6, 10)

    classes = ["GO", "IN", "OUT", "SLANT"]
    y_true = np.array([0, 1, 1, 2, 2, 3])
    y_pred = np.array([0, 2, 1, 1, 2, 3])
    cm = np.array([
        [1, 0, 0, 0],
        [0, 1, 1, 0],
        [0, 1, 1, 0],
        [0, 0, 0, 1],
    ])
    pairs = G5.top_confused_pairs(cm, classes, k=3)
    assert len(pairs) == 2
    assert set(zip(pairs["gercek"], pairs["tahmin"])) == {("IN", "OUT"), ("OUT", "IN")}

    pos_df = G5.position_f1_table(
        y_true, y_pred, np.array(["WR", "SLOT_WR", "TE", "WR", "TE", "RB"]), n_cls=4
    )
    assert set(pos_df["pozisyon"]) == {"WR", "SLOT_WR", "TE", "DİĞER"}

    start_y = np.array([26.0, 25.0, 27.0, 10.0, 42.0, 12.0], dtype=np.float32)
    center_df = G5.center_proximity_analysis(y_true, y_pred, start_y, classes, band_yd=5.0)
    assert len(center_df) == 2
    assert center_df["ornek"].sum() == 6


def test_gorev_c1_genisletme_smoke_runs_with_synthetic_data(nfl_data, monkeypatch):
    monkeypatch.setattr(G5, "DEVICE", torch.device("cpu"))
    monkeypatch.setattr(C1, "CACHE", nfl_data["cache_dir"] / "route_sequences.npz")

    G5.main([
        "--quick",
        "--models", "1D-CNN", "GRU", "LSTM", "TCN-ResNet", "Transformer", "1D-CNN + Artırma",
    ])

    out_dir = nfl_data["output_dir"] / "gorev_c1_genisletme_quick"
    assert out_dir.is_relative_to(nfl_data["output_dir"])

    for filename in [
        "RAPOR.md",
        "katman_metrikleri.csv",
        "ozet.csv",
        "test_cnn_karsilastirma.csv",
        "zaman_testi.csv",
        "mcnemar.csv",
        "sinif_bazinda_f1.csv",
        "pencere_analizi.csv",
        "pencere_uzunlugu.png",
        "karisiklik_matrisi.png",
        "karisan_ciftler.csv",
        "karisan_ciftler.png",
        "pozisyon_f1.csv",
        "pozisyon_f1.png",
        "saha_merkezi_analizi.csv",
        "calisma.json",
    ]:
        assert (out_dir / filename).is_file(), f"Missing output: {filename}"

    report_text = (out_dir / "RAPOR.md").read_text(encoding="utf-8")
    assert "McNemar" in report_text
    assert "Pencere uzunluğu analizi" in report_text
    assert "Hata analizi" in report_text
    assert "Saha merkezi yakınlığı" in report_text
    assert "H-G5a" in report_text
    assert "H-G5b" in report_text

    summary = json.loads((out_dir / "calisma.json").read_text(encoding="utf-8"))
    assert summary["quick"] is True
    assert summary["n_splits"] == 2
    assert summary["epochs"] == 2
