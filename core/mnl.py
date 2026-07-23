"""Multinomial Logit mode-choice model.

Fixed 3-alternative choice set (LRT / Angkot / Kendaraan_Pribadi) and
pre-estimated beta parameters, per the original research spec — see
docs/rule.md §5 for why BRT does not get its own alternative here.
"""

import math
from typing import Dict, Optional

MODES = ("LRT", "Angkot", "Kendaraan_Pribadi")
REQUIRED_ATTRIBUTE_KEYS = ("time", "cost", "comfort", "accessibility", "transfers")

DEFAULT_BETA: Dict[str, float] = {
    "intercept_LRT": 0.2,
    "intercept_Angkot": -0.5,
    "intercept_Kendaraan_Pribadi": 0.8,
    "time": -0.050,
    "cost": -0.001,
    "comfort": 0.300,
    "accessibility": 0.250,
    "transfers": -2.0,
}


class MultinomialLogitModel:
    """Predicts mode-choice probabilities for a set of route attributes."""

    def __init__(self, beta: Optional[Dict[str, float]] = None):
        self.beta = dict(beta) if beta is not None else dict(DEFAULT_BETA)

    def calculate_utility(self, mode: str, route_attributes: Dict[str, float]) -> float:
        missing = [key for key in REQUIRED_ATTRIBUTE_KEYS if key not in route_attributes]
        if missing:
            raise ValueError(f"route_attributes missing required keys: {missing}")

        time_norm = route_attributes["time"] / 60
        cost_norm = route_attributes["cost"] / 100000
        comfort = route_attributes["comfort"]
        accessibility = route_attributes["accessibility"]
        transfers = route_attributes["transfers"]

        intercept = self.beta[f"intercept_{mode}"]
        return (
            intercept
            + self.beta["time"] * time_norm
            + self.beta["cost"] * cost_norm
            + self.beta["comfort"] * comfort
            + self.beta["accessibility"] * accessibility
            + self.beta["transfers"] * transfers
        )

    def calculate_probabilities(
        self, attributes_by_mode: Dict[str, Dict[str, float]]
    ) -> Dict[str, float]:
        """attributes_by_mode must have one entry per MODES key, each mode's
        own time/cost/comfort/accessibility/transfers. Feeding the same
        attributes to all three modes makes softmax shift-invariant and the
        output constant regardless of input — see docs/rule.md §5."""
        missing_modes = [mode for mode in MODES if mode not in attributes_by_mode]
        if missing_modes:
            raise ValueError(f"attributes_by_mode missing required modes: {missing_modes}")

        utilities = {
            mode: self.calculate_utility(mode, attributes_by_mode[mode]) for mode in MODES
        }

        v_max = max(utilities.values())
        exp_values = {mode: math.exp(v - v_max) for mode, v in utilities.items()}
        total = sum(exp_values.values())

        return {mode: value / total for mode, value in exp_values.items()}

    @staticmethod
    def get_recommended_mode(probabilities: Dict[str, float]) -> str:
        return max(probabilities, key=probabilities.get)
