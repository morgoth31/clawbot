"""Tests TDD CB-014 : contrat de signe feedback (car_type=2) et source unique clawbot_base_driver.

Traçabilité : S1-04, INV-06, CB-014.
Note : ne modifie ni ne masque tests/test_cmd_vel_scaling.py (en attente de confirmation banc T4).
"""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clawbot_base_driver"))

from clawbot_base_driver.cmd_scaling import (  # noqa: E402
    FEEDBACK_SIGN,
    MAX_ANGULAR,
    MAX_LINEAR,
    feedback,
    ramp_cmd,
    scale_cmd_vel,
)


def test_feedback_sign_default_is_positive_for_car_type_2():
    """Avec car_type=2 (X3 Plus moteurs 520), le retour encodeur est natif (signe +1.0)."""
    assert FEEDBACK_SIGN == 1.0
    assert feedback(0.05) == pytest.approx(0.05)
    assert feedback(-0.843) == pytest.approx(-0.843)
    assert feedback(0.0) == 0.0


def test_feedback_explicit_sign_validation():
    """Le paramètre explicite sign accepte uniquement -1.0 ou +1.0 (TDD CB-014)."""
    assert feedback(-0.843, sign=-1.0) == pytest.approx(0.843)
    assert feedback(0.745, sign=-1.0) == pytest.approx(-0.745)
    assert feedback(0.745, sign=1.0) == pytest.approx(0.745)
    for bad in (0.0, 2.0, -2.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            feedback(0.5, sign=bad)


def test_feedback_rejects_non_finite_and_none():
    """Aucune valeur NaN, infinie ou None ne doit sortir de feedback()."""
    for bad in (None, float("nan"), float("inf"), float("-inf")):
        out = feedback(bad)
        assert math.isfinite(out) and out == 0.0


def test_scale_cmd_vel_respects_bounds_and_non_finite():
    vx, vy, wz = scale_cmd_vel(5.0, -5.0, 10.0)
    assert vx == MAX_LINEAR
    assert vy == -MAX_LINEAR
    assert wz == MAX_ANGULAR
    assert scale_cmd_vel(float("nan"), float("inf"), float("-inf")) == (0.0, 0.0, 0.0)


def test_ramp_cmd_never_exceeds_step():
    out = ramp_cmd((0.0, 0.0, 0.0), (0.35, -0.35, 1.0), max_delta=0.05)
    assert out == pytest.approx((0.05, -0.05, 0.05))
