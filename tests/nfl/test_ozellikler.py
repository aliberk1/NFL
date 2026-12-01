import numpy as np


def test_tracking_summary_has_one_row_per_player_and_centered_drill_z_scores(nfl_data):
    from nfl.ozellikler import _attempt_frames, tracking_summary

    tracking = _attempt_frames()
    first_attempt = tracking[tracking["attempt"] == 1]
    summary = tracking_summary(first_attempt)

    assert summary["nfl_id"].is_unique
    assert set(summary["nfl_id"]) == set(nfl_data["player_ids"])
    assert abs(summary["trk_peak_s_z"].mean()) < 1e-10


def test_build_sequences_shapes_masks_and_uses_cache(nfl_data, monkeypatch):
    import nfl.ozellikler as ozellikler

    player_ids = nfl_data["player_ids"]
    tracking = ozellikler._attempt_frames()
    sequences = ozellikler.build_sequences(player_ids, ct=tracking)

    assert sequences["seq"].shape == (360, 200, 4)
    assert sequences["mask"].shape == (360, 200)
    assert set(np.unique(sequences["mask"].sum(axis=1))) == {40.0, 41.0, 42.0}
    assert (nfl_data["cache_dir"] / "combine_sequences.npz").is_file()

    def fail_if_recomputed():
        raise AssertionError("cached sequences should be reused")

    monkeypatch.setattr(ozellikler, "_attempt_frames", fail_if_recomputed)
    cached = ozellikler.build_sequences(player_ids)
    np.testing.assert_array_equal(cached["seq"], sequences["seq"])
    np.testing.assert_array_equal(cached["mask"], sequences["mask"])

