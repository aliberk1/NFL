import numpy as np
import pandas as pd
import torch

from nfl import modeller


def test_sklearn_imputer_learns_only_from_training_indices():
    ctx = {
        "X": pd.DataFrame({"feature": [1.0, 2.0, 3.0, 4.0, 1000.0, np.nan]}),
        "y": np.array([0, 0, 1, 1, 1, 0]),
    }
    model = modeller.SkModel("LogReg", ["feature"]).fit(ctx, np.array([0, 1, 2, 3]))
    learned_median = model.pipe.named_steps["simpleimputer"].statistics_[0]

    assert learned_median == 2.5
    assert learned_median != np.nanmedian(ctx["X"]["feature"])


def test_cnn_model_fits_and_predicts_on_cpu(monkeypatch):
    if not torch.backends.mps.is_available():
        assert modeller.DEVICE.type == "cpu"
    monkeypatch.setattr(modeller, "DEVICE", torch.device("cpu"))
    n_players, n_frames, n_channels = 20, 8, 4
    rng = np.random.default_rng(19)
    seq = rng.normal(size=(n_players, n_frames, n_channels)).astype(np.float32)
    mask = np.ones((n_players, n_frames), dtype=np.float32)
    mask[:, -2:] = 0
    seq[:, -2:] = 0
    ctx = {
        "X": pd.DataFrame({"unused": np.arange(n_players)}),
        "y": np.tile(np.array([0, 1]), n_players // 2),
        "seq": {
            "seq": seq,
            "mask": mask,
            "drill": np.zeros(n_players, dtype=np.int64),
            "owner": np.arange(n_players, dtype=np.int64),
            "vocab": np.array(["FORTY_YARD_DASH"]),
        },
    }
    model = modeller.CNNModel("tiny", seed=7, epochs=2, batch=4, patience=2, max_len=n_frames)
    predictions = model.fit(ctx, np.arange(n_players)).predict(ctx, np.arange(n_players))

    assert predictions.shape == (n_players,)
    assert np.all((predictions >= 0) & (predictions <= 1))
