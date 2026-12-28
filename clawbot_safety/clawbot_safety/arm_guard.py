"""Garde du bras S1 et interverrouillage exclusif base/bras (logique pure hors rclpy).

Traçabilité : S1-03, S1-09, INV-02, INV-07, V01, V04, CB-022.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Optional, Sequence

AUTHORIZED_ARM_SOURCES = frozenset({"arm_controller", "skill_server"})
SERVO_ID_MIN = 1
SERVO_ID_MAX = 6
ANGLE_MIN_DEG = 0.0
ANGLE_MAX_DEG = 270.0


class GripperSafeMode(str, Enum):
    HOLD_GRIP = "HOLD_GRIP"
    OPEN_IDLE = "OPEN_IDLE"


@dataclass(frozen=True)
class ArmCommand:
    source: str
    servo_id: int
    angle_deg: float


@dataclass(frozen=True)
class ArmDecision:
    allowed: bool
    reason: str


class ArmGuard:
    """Filtre unique autorisant une commande bras/pince vers `/arm/servo_cmd_safe`."""

    def __init__(self, max_age_s: float = 1.0) -> None:
        self.max_age_s = float(max_age_s)

    def evaluate(
        self,
        cmd: ArmCommand,
        base_locked: bool,
        estop_latched: bool,
        measured_angles: Sequence[float],
        measured_age_s: float,
    ) -> ArmDecision:
        src = (cmd.source or "").strip().lower()
        if src not in AUTHORIZED_ARM_SOURCES:
            return ArmDecision(False, f"SOURCE_REFUSED:{cmd.source!r}")
        if estop_latched:
            return ArmDecision(False, "ESTOP_LATCHED")
        if not base_locked:
            return ArmDecision(False, "BASE_NOT_LOCKED")
        if not math.isfinite(measured_age_s) or measured_age_s < 0.0 or measured_age_s > self.max_age_s:
            return ArmDecision(False, f"STALE_MEASUREMENT:{measured_age_s}")
        if len(measured_angles) < 6:
            return ArmDecision(False, f"INVALID_MEASUREMENT:len={len(measured_angles)}")
        for idx, ang in enumerate(measured_angles[:6], start=1):
            if not math.isfinite(ang) or ang < ANGLE_MIN_DEG or ang > ANGLE_MAX_DEG:
                return ArmDecision(False, f"INVALID_MEASUREMENT:servo_{idx}={ang}")
        if not (SERVO_ID_MIN <= cmd.servo_id <= SERVO_ID_MAX):
            return ArmDecision(False, f"INVALID_SERVO_ID:{cmd.servo_id}")
        if not math.isfinite(cmd.angle_deg) or not (ANGLE_MIN_DEG <= cmd.angle_deg <= ANGLE_MAX_DEG):
            return ArmDecision(False, f"OUT_OF_BOUNDS:{cmd.angle_deg}")
        return ArmDecision(True, "OK")

    @staticmethod
    def gripper_safe_action(carrying_object: Optional[bool]) -> GripperSafeMode:
        """S1-03 : bras et pince traités séparément ; charge inconnue (None) -> HOLD_GRIP conservateur."""
        if carrying_object is False:
            return GripperSafeMode.OPEN_IDLE
        return GripperSafeMode.HOLD_GRIP
