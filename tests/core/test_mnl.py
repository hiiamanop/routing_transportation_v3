import pytest

from core.mnl import DEFAULT_BETA, MultinomialLogitModel


def attrs(time, cost, comfort, accessibility, transfers):
    return {"time": time, "cost": cost, "comfort": comfort, "accessibility": accessibility, "transfers": transfers}


def test_lrt_utility_matches_section4_normalization():
    """Prompt §4 states Cost_normalized = Cost_Rp / 100000 (also matches the
    inline docstring example in §4 itself: cost 15000 -> cost_norm 0.15).
    Appendix §15 Example 2 instead divides by 1000, which is inconsistent
    with §4's own stated formula — we follow §4 (see docs/rule.md)."""
    model = MultinomialLogitModel()

    utility = model.calculate_utility("LRT", attrs(18, 6000, 4.5, 4.5, 0))

    assert utility == pytest.approx(2.660, abs=0.001)


def test_probabilities_sum_to_one():
    model = MultinomialLogitModel()
    by_mode = {
        "LRT": attrs(30, 15000, 4.5, 4.5, 1),
        "Angkot": attrs(30, 15000, 4.5, 4.5, 1),
        "Kendaraan_Pribadi": attrs(24, 0, 4.5, 5.0, 0),
    }

    probabilities = model.calculate_probabilities(by_mode)

    assert sum(probabilities.values()) == pytest.approx(1.0, abs=0.001)


def test_probabilities_in_valid_range():
    model = MultinomialLogitModel()
    by_mode = {
        "LRT": attrs(30, 15000, 4.5, 4.5, 1),
        "Angkot": attrs(30, 15000, 4.5, 4.5, 1),
        "Kendaraan_Pribadi": attrs(24, 0, 4.5, 5.0, 0),
    }

    probabilities = model.calculate_probabilities(by_mode)

    assert all(0.0 <= p <= 1.0 for p in probabilities.values())


def test_probabilities_has_three_fixed_modes():
    model = MultinomialLogitModel()
    by_mode = {
        "LRT": attrs(30, 15000, 4.5, 4.5, 1),
        "Angkot": attrs(30, 15000, 4.5, 4.5, 1),
        "Kendaraan_Pribadi": attrs(24, 0, 4.5, 5.0, 0),
    }

    probabilities = model.calculate_probabilities(by_mode)

    assert set(probabilities.keys()) == {"LRT", "Angkot", "Kendaraan_Pribadi"}


def test_recommended_mode_is_highest_probability():
    model = MultinomialLogitModel()
    probabilities = {"LRT": 0.6, "Angkot": 0.1, "Kendaraan_Pribadi": 0.3}

    assert model.get_recommended_mode(probabilities) == "LRT"


def test_slower_public_transit_shifts_probability_toward_driving():
    """Regression test for the degeneracy bug: per-mode attributes must
    actually let the model respond to route quality, unlike feeding the
    same attributes dict to all three alternatives (which is shift-invariant
    under softmax and always returns the same distribution)."""
    model = MultinomialLogitModel()
    fast_transit = {
        "LRT": attrs(20, 6000, 4.5, 4.5, 0),
        "Angkot": attrs(20, 6000, 4.5, 4.5, 0),
        "Kendaraan_Pribadi": attrs(24, 0, 4.5, 5.0, 0),
    }
    slow_transit = {
        "LRT": attrs(90, 6000, 4.5, 4.5, 3),
        "Angkot": attrs(90, 6000, 4.5, 4.5, 3),
        "Kendaraan_Pribadi": attrs(24, 0, 4.5, 5.0, 0),
    }

    p_fast = model.calculate_probabilities(fast_transit)
    p_slow = model.calculate_probabilities(slow_transit)

    assert p_slow["Kendaraan_Pribadi"] > p_fast["Kendaraan_Pribadi"]


def test_calculate_probabilities_raises_on_missing_mode():
    model = MultinomialLogitModel()
    by_mode = {
        "LRT": attrs(30, 15000, 4.5, 4.5, 1),
        "Angkot": attrs(30, 15000, 4.5, 4.5, 1),
        # Kendaraan_Pribadi missing
    }

    with pytest.raises(ValueError):
        model.calculate_probabilities(by_mode)


def test_calculate_utility_raises_on_missing_attribute_key():
    model = MultinomialLogitModel()
    incomplete = {"time": 30, "cost": 15000, "comfort": 4.5}  # missing accessibility, transfers

    with pytest.raises(ValueError):
        model.calculate_utility("LRT", incomplete)


def test_numerically_stable_for_large_utilities():
    huge_beta = dict(DEFAULT_BETA)
    huge_beta["comfort"] = 1000.0
    model = MultinomialLogitModel(beta=huge_beta)
    by_mode = {
        "LRT": attrs(1, 0, 5.0, 5.0, 0),
        "Angkot": attrs(1, 0, 5.0, 5.0, 0),
        "Kendaraan_Pribadi": attrs(1, 0, 5.0, 5.0, 0),
    }

    probabilities = model.calculate_probabilities(by_mode)

    assert sum(probabilities.values()) == pytest.approx(1.0, abs=0.001)
    assert all(p == p for p in probabilities.values())  # no NaN
