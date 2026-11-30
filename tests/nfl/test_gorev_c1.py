import numpy as np

from nfl.gorev_c1 import handcrafted


def test_handcrafted_forward_path_points_forward():
    seq = np.zeros((1, 35, 6), dtype=np.float32)
    seq[0, :, 0] = np.arange(35, dtype=np.float32) * 0.2
    mask = np.ones((1, 35), dtype=np.float32)

    features = handcrafted(seq, mask)

    assert abs(features.loc[0, "final_dir"]) < 1e-12
    assert features.loc[0, "max_dx"] > 0
