def test_load_players_start_rate_threshold_and_undrafted_pick(nfl_data):
    from nfl.veri import load_players

    players = load_players().set_index("nfl_id")
    threshold_player = players.loc[100_001]
    below_threshold_player = players.loc[100_004]
    undrafted_player = players.loc[100_000]

    assert threshold_player["start_rate"] == 0.5
    assert threshold_player["y_starter"] == 1
    assert below_threshold_player["start_rate"] < 0.5
    assert below_threshold_player["y_starter"] == 0
    assert undrafted_player["pick_filled"] == 262

