"""Proprioception physique du bras — 6 servos mesurés avec âge et validité (CB-030 / BDD-03).

Traçabilité : S1-09, S1-10, INV-06, INV-07, V04, BDD-03.
Règle absolue : une consigne (/arm/joint_states) n'est JAMAIS promue en mesure physique.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Dict, Optional, Sequence, Tuple

REST_POSE_DEG: Tuple[float, ...] = (90.0, 180.0, 0.0, 0.0, 90.0)
REST_TOL_DEG: float = 5.0
SERVO_LIMITS_DEG: Dict[int, Tuple[float, float]] = {
    1: (0.0, 180.0),
    2: (0.0, 180.0),
    3: (0.0, 180.0),
    4: (0.0, 180.0),
    5: (0.0, 270.0),
    6: (0.0, 180.0),
}
SERVO_JOINT_MAP: Dict[int, str] = {
    1: "arm_joint1",
    2: "arm_joint2",
    3: "arm_joint3",
    4: "arm_joint4",
    5: "arm_joint5",
    6: "grip_joint",
}


class JointValueStatus(str, Enum):
    MEASURED = "MEASURED"
    COMMANDED = "COMMANDED"
    ESTIMATED = "ESTIMATED"
    INVALID = "INVALID"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ServoSample:
    servo_id: int
    joint_name: str
    value_deg: Optional[float]
    status: JointValueStatus
    acquired_mono_s: Optional[float]
    received_mono_s: Optional[float]
    age_s: Optional[float]
    reason: str = ""


class ArmProprioception:
    """Chaîne indépendante de suivi des 6 servos mesurés (horloge monotone)."""

    def __init__(self, max_age_s: float = 1.5) -> None:
        self.max_age_s = float(max_age_s)
        self._measured: Dict[int, dict] = {}
        self._commanded: Dict[int, dict] = {}

    def record_commanded(self, servo_id: int, angle_deg: float, now_mono: float) -> None:
        """Enregistre une consigne (séparée des mesures — ne modifie jamais l'état mesuré)."""
        if servo_id in SERVO_JOINT_MAP:
            self._commanded[servo_id] = {"angle_deg": float(angle_deg), "stamp": float(now_mono)}

    def record_measured(
        self,
        servo_id: int,
        raw_angle_deg: float,
        acquired_mono_s: float,
        received_mono_s: Optional[float] = None,
    ) -> None:
        if servo_id not in SERVO_LIMITS_DEG:
            return
        recv = float(acquired_mono_s if received_mono_s is None else received_mono_s)
        low, high = SERVO_LIMITS_DEG[servo_id]
        valid = math.isfinite(raw_angle_deg) and (low <= raw_angle_deg <= high)
        self._measured[servo_id] = {
            "raw": float(raw_angle_deg) if math.isfinite(raw_angle_deg) else None,
            "valid": valid,
            "acquired": float(acquired_mono_s),
            "received": recv,
            "reason": "" if valid else f"raw_out_of_range({raw_angle_deg!r})",
        }

    def get_servo_state(self, servo_id: int, now_mono: float) -> ServoSample:
        jname = SERVO_JOINT_MAP.get(servo_id, f"unknown_{servo_id}")
        entry = self._measured.get(servo_id)
        if entry is None:
            return ServoSample(servo_id, jname, None, JointValueStatus.UNKNOWN, None, None, None, "never_measured")
        age = float(now_mono) - entry["acquired"]
        if not entry["valid"]:
            return ServoSample(
                servo_id, jname, None, JointValueStatus.INVALID,
                entry["acquired"], entry["received"], age, entry["reason"],
            )
        if age < 0.0 or age > self.max_age_s:
            return ServoSample(
                servo_id, jname, None, JointValueStatus.STALE,
                entry["acquired"], entry["received"], age, f"age={age:.3f}s>{self.max_age_s}s",
            )
        return ServoSample(
            servo_id, jname, entry["raw"], JointValueStatus.MEASURED,
            entry["acquired"], entry["received"], age, "ok",
        )

    def snapshot(self, now_mono: float) -> Dict[int, ServoSample]:
        return {sid: self.get_servo_state(sid, now_mono) for sid in range(1, 7)}

    def is_in_transport_envelope(
        self,
        now_mono: float,
        rest_pose_deg: Sequence[float] = REST_POSE_DEG,
        tol_deg: float = REST_TOL_DEG,
    ) -> Tuple[bool, str]:
        """REQ-ARM-004 / INV-07 : vrai uniquement si les 6 servos sont MEASURED/frais et 1..5 dans l'enveloppe."""
        snap = self.snapshot(now_mono)
        for sid in range(1, 7):
            s = snap[sid]
            if s.status != JointValueStatus.MEASURED or s.value_deg is None:
                return False, f"ARM_NOT_AT_REST:servo_{sid}_{s.status.value}"
        for idx, target in enumerate(rest_pose_deg, start=1):
            val = snap[idx].value_deg
            if val is None or abs(val - target) > tol_deg:
                return False, f"ARM_NOT_AT_REST:servo_{idx}={val}_vs_{target}+-{tol_deg}"
        return True, "AT_REST_MEASURED"
