"""Tests TDD & BDD-03 pour CB-030 : proprioception bras (6 servos, mesure != consigne)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.arm_proprioception import ArmProprioception, JointValueStatus  # noqa: E402


def test_bdd03_commanded_pose_never_becomes_measured_state():
    """BDD-03 / V04 / INV-06 : publier une consigne ne rend jamais un joint mesuré."""
    arm = ArmProprioception(max_age_s=1.5)
    for sid, ang in zip(range(1, 7), (90.0, 180.0, 0.0, 0.0, 90.0, 149.0)):
        arm.record_commanded(sid, ang, now_mono=10.0)

    # Aucune mesure reçue -> tous UNKNOWN, transport refusé
    snap = arm.snapshot(now_mono=10.1)
    assert all(s.status == JointValueStatus.UNKNOWN for s in snap.values())
    ok, reason = arm.is_in_transport_envelope(now_mono=10.1)
    assert ok is False
    assert "ARM_NOT_AT_REST" in reason


def test_servo3_invalid_blocks_transport_even_when_others_valid():
    """S1-09 / BDD-03 : servo 3 à -1 invalide l'enveloppe de transport."""
    arm = ArmProprioception(max_age_s=1.5)
    for sid, ang in zip(range(1, 7), (90.0, 180.0, -1.0, 0.0, 90.0, 149.0)):
        arm.record_measured(sid, ang, acquired_mono_s=20.0, received_mono_s=20.02)

    s3 = arm.get_servo_state(3, now_mono=20.1)
    assert s3.status == JointValueStatus.INVALID
    assert s3.value_deg is None
    ok, reason = arm.is_in_transport_envelope(now_mono=20.1)
    assert ok is False
    assert "servo_3_INVALID" in reason


def test_stale_servo_and_valid_rest_envelope():
    """S1-09 : mesure fraîche valide autorise transport ; mesure périmée refuse."""
    arm = ArmProprioception(max_age_s=1.5)
    for sid, ang in zip(range(1, 7), (90.0, 180.0, 0.0, 0.0, 90.0, 149.0)):
        arm.record_measured(sid, ang, acquired_mono_s=30.0)

    ok_fresh, reason_fresh = arm.is_in_transport_envelope(now_mono=30.5)
    assert ok_fresh is True
    assert reason_fresh == "AT_REST_MEASURED"

    ok_stale, reason_stale = arm.is_in_transport_envelope(now_mono=32.0)
    assert ok_stale is False
    assert "STALE" in reason_stale
