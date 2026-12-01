import numpy as np
from scipy import stats

from nfl.degerlendirme import corrected_ttest, cv_splits, holm


def test_corrected_ttest_identical_scores_and_manual_example():
    t, p = corrected_ttest([0.5, 0.7], [0.5, 0.7], n_train=20, n_test=5)
    assert t == 0
    assert p == 1

    a = np.array([0.75, 0.65, 0.80, 0.70])
    b = np.array([0.65, 0.65, 0.70, 0.60])
    # Differences are [0.1, 0, 0.1, 0.1], mean 0.075, sample variance 0.0025.
    expected_t = 0.075 / np.sqrt((1 / 4 + 5 / 20) * 0.0025)
    expected_p = 2 * stats.t.sf(abs(expected_t), df=3)
    actual_t, actual_p = corrected_ttest(a, b, n_train=20, n_test=5)
    np.testing.assert_allclose([actual_t, actual_p], [expected_t, expected_p])


def test_holm_matches_known_adjusted_p_values():
    np.testing.assert_allclose(holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])


def test_cv_splits_tests_each_sample_once_per_repeat():
    strata = np.repeat([0, 1, 2], 10)
    splits = cv_splits(strata, n_splits=5, n_repeats=3, seed=42)

    assert len(splits) == 15
    for repeat in range(3):
        test_indices = np.concatenate([te for rep, _, _, te in splits if rep == repeat])
        np.testing.assert_array_equal(np.sort(test_indices), np.arange(len(strata)))

