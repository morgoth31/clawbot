"""Tests TDD & négatifs V01/V04 pour CB-020 (cloisonnement legacy, limites unifiées) et CB-022 (garde bras).

Traçabilité : S1-01, S1-03, S1-04, COG-02, DIA-05, INV-02, INV-07, INV-08, V01, V04.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))
sys.path.insert(0, str(ROOT / "clawbot_base_driver"))

from clawbot_base_driver.cmd_scaling import MAX_ANGULAR, MAX_LINEAR  # noqa: E402
from clawbot_safety.arm_guard import ArmCommand, ArmGuard, GripperSafeMode  # noqa: E402


# ── CB-020 : Cloisonnement legacy, systemd et limites unifiées ───────────────

def test_driver_service_does_not_require_legacy_hardware_service():
    """F15 / DIA-05 : ros2-driver-node.service ne doit plus dépendre de ros2-hardware-service."""
    txt = (ROOT / "services" / "ros2-driver-node.service").read_text(encoding="utf-8")
    assert "Requires=ros2-hardware-service.service" not in txt


def test_rosbridge_service_binds_localhost_only():
    """F06 / COG-02 : rosbridge.service doit être lié à 127.0.0.1 (pas 0.0.0.0)."""
    txt = (ROOT / "services" / "rosbridge.service").read_text(encoding="utf-8")
    assert "address:=127.0.0.1" in txt


def test_base_driver_uses_single_source_velocity_limits_and_safe_servo_topic():
    """F03 / F08 / S1-03 / S1-04 : limites unifiées avec cmd_scaling et topic servo sécurisé."""
    txt = (ROOT / "clawbot_base_driver" / "clawbot_base_driver" / "base_driver.py").read_text(encoding="utf-8")
    assert "declare_parameter('xlinear_limit', MAX_LINEAR)" in txt
    assert "declare_parameter('angular_limit', MAX_ANGULAR)" in txt
    assert not re.search(r'create_subscription\([^)]*["\']servo_ctrl["\']', txt)
    assert "/arm/servo_cmd_safe" in txt
    assert MAX_LINEAR == 0.35 and MAX_ANGULAR == 2.0


# ── CB-022 : Garde du bras et interverrouillage exclusif base/bras ───────────

def _valid_measured_servos():
    return [90.0, 180.0, 10.0, 10.0, 90.0, 90.0]


def test_arm_guard_rejects_unauthorized_s2_and_legacy_sources():
    """INV-02 / V01 : S2 (Hermes) et les ponts legacy ne peuvent jamais commander le bras directement."""
    guard = ArmGuard()
    for bad_source in ("hermes", "s2", "hardware_service", "rosbridge", "legacy", ""):
        cmd = ArmCommand(source=bad_source, servo_id=1, angle_deg=90.0)
        dec = guard.evaluate(
            cmd,
            base_locked=True,
            estop_latched=False,
            measured_angles=_valid_measured_servos(),
            measured_age_s=0.1,
        )
        assert dec.allowed is False
        assert "SOURCE_REFUSED" in dec.reason


def test_arm_guard_enforces_base_locked_interlock():
    """INV-07 : aucune commande bras autorisée si la base n'est pas immobilisée et verrouillée."""
    guard = ArmGuard()
    cmd = ArmCommand(source="arm_controller", servo_id=2, angle_deg=120.0)
    dec = guard.evaluate(
        cmd,
        base_locked=False,
        estop_latched=False,
        measured_angles=_valid_measured_servos(),
        measured_age_s=0.1,
    )
    assert dec.allowed is False
    assert "BASE_NOT_LOCKED" in dec.reason


def test_arm_guard_rejects_invalid_or_stale_servo_measurements():
    """S1-03 / S1-09 / BDD-03 : servo illisible (-1) ou mesure périmée -> refus."""
    guard = ArmGuard(max_age_s=1.0)
    cmd = ArmCommand(source="arm_controller", servo_id=1, angle_deg=95.0)

    # Servo 3 illisible (-1)
    bad_angles = [90.0, 180.0, -1.0, 10.0, 90.0, 90.0]
    d1 = guard.evaluate(cmd, base_locked=True, estop_latched=False, measured_angles=bad_angles, measured_age_s=0.1)
    assert d1.allowed is False
    assert "INVALID_MEASUREMENT" in d1.reason

    # Mesure périmée
    d2 = guard.evaluate(
        cmd, base_locked=True, estop_latched=False, measured_angles=_valid_measured_servos(), measured_age_s=1.5
    )
    assert d2.allowed is False
    assert "STALE_MEASUREMENT" in d2.reason


def test_arm_guard_allows_valid_command_and_separates_gripper_safe_state():
    """S1-03 : commande valide autorisée ; bras et pince ont des états sûrs distincts."""
    guard = ArmGuard()
    cmd = ArmCommand(source="arm_controller", servo_id=1, angle_deg=95.0)
    ok = guard.evaluate(
        cmd,
        base_locked=True,
        estop_latched=False,
        measured_angles=_valid_measured_servos(),
        measured_age_s=0.1,
    )
    assert ok.allowed is True
    assert ok.reason == "OK"

    # État sûr pince chargée : maintien plutôt que relâchement automatique
    assert guard.gripper_safe_action(carrying_object=True) == GripperSafeMode.HOLD_GRIP
    assert guard.gripper_safe_action(carrying_object=False) == GripperSafeMode.OPEN_IDLE
