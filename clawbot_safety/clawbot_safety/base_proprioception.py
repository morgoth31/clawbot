"""Proprioception base : IMU, LiDAR et batterie avec fraîcheur acquisition vs réception (CB-031 / BDD-02).

Traçabilité : S1-06, S1-07, S1-08, ENE-01, INV-03, INV-06, V03, BDD-02.
Note : un quaternion identité n'est PAS systématiquement invalide ; sa validité dépend
de sa provenance (`orientation_covariance[0] >= 0`), de sa norme unitaire et de sa fraîcheur.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Optional, Sequence, Tuple

GRAVITY_MS2 = 9.80665
DYN_ACCEL_TOL_MS2 = 1.5
BATTERY_FLOOR_V = 10.5  # Seuil protecteur existant inchangé (thresholds.py)


class QualityStatus(str, Enum):
    VALID = "VALID"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    INVALID = "INVALID"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class AttitudeEstimate:
    roll_deg: Optional[float]
    pitch_deg: Optional[float]
    status: QualityStatus
    source: str
    acquisition_age_s: Optional[float]
    reception_delay_s: Optional[float]
    reason: str = ""


@dataclass(frozen=True)
class ScanObservation:
    front_m: Optional[float]
    status: QualityStatus
    acquisition_age_s: Optional[float]
    reason: str = ""


@dataclass(frozen=True)
class BatteryObservation:
    voltage_v: Optional[float]
    soc_pct: Optional[float]  # Toujours None tant qu'aucun BMS/jauge n'est qualifié (ENE-01)
    status: QualityStatus
    acquisition_age_s: Optional[float]
    reason: str = ""


def _quat_to_roll_pitch_deg(qx: float, qy: float, qz: float, qw: float) -> Tuple[float, float]:
    sinr = 2.0 * (qw * qx + qy * qz)
    cosr = 1.0 - 2.0 * (qx * qx + qy * qy)
    roll = math.degrees(math.atan2(sinr, cosr))
    sinp = max(-1.0, min(1.0, 2.0 * (qw * qy - qz * qx)))
    pitch = math.degrees(math.asin(sinp))
    return roll, pitch


class ImuAttitudeEstimator:
    """Évalue l'attitude IMU en distinguant quaternion valide, accéléro de repli et état UNKNOWN."""

    def __init__(self, max_age_s: float = 2.0, max_rx_delay_s: float = 0.5) -> None:
        self.max_age_s = float(max_age_s)
        self.max_rx_delay_s = float(max_rx_delay_s)

    def evaluate(
        self,
        quat_xyzw: Tuple[float, float, float, float],
        orientation_cov0: float,
        accel_xyz: Tuple[float, float, float],
        acquired_mono_s: float,
        received_mono_s: float,
        now_mono_s: float,
    ) -> AttitudeEstimate:
        acq_age = float(now_mono_s) - float(acquired_mono_s)
        rx_delay = float(received_mono_s) - float(acquired_mono_s)
        if acq_age < 0.0 or acq_age > self.max_age_s:
            return AttitudeEstimate(None, None, QualityStatus.STALE, "none", acq_age, rx_delay, "imu_stale")
        if rx_delay < 0.0 or rx_delay > self.max_rx_delay_s:
            return AttitudeEstimate(None, None, QualityStatus.STALE, "none", acq_age, rx_delay, "imu_rx_delayed")

        # 1. Quaternion utilisable si covariance[0] >= 0 (même s'il vaut (0,0,0,1) : robot à plat!)
        if math.isfinite(orientation_cov0) and orientation_cov0 >= 0.0:
            if all(math.isfinite(v) for v in quat_xyzw):
                norm = math.sqrt(sum(v * v for v in quat_xyzw))
                if abs(norm - 1.0) <= 1e-2:
                    r, p = _quat_to_roll_pitch_deg(*[v / norm for v in quat_xyzw])
                    return AttitudeEstimate(r, p, QualityStatus.VALID, "quaternion", acq_age, rx_delay, "ok")
            return AttitudeEstimate(None, None, QualityStatus.INVALID, "quaternion", acq_age, rx_delay, "bad_quat")

        # 2. Quaternion non fourni (orientation_covariance[0] == -1) : repli accéléromètre statique
        if not all(math.isfinite(v) for v in accel_xyz):
            return AttitudeEstimate(None, None, QualityStatus.INVALID, "accel", acq_age, rx_delay, "non_finite_accel")
        ax, ay, az = accel_xyz
        mag = math.sqrt(ax * ax + ay * ay + az * az)
        if abs(mag - GRAVITY_MS2) > DYN_ACCEL_TOL_MS2:
            return AttitudeEstimate(
                None, None, QualityStatus.UNKNOWN, "accel_rejected",
                acq_age, rx_delay, f"dynamic_accel(|a|={mag:.2f})",
            )
        roll = math.degrees(math.atan2(ay, az))
        pitch = math.degrees(math.atan2(-ax, math.sqrt(ay * ay + az * az)))
        return AttitudeEstimate(
            roll, pitch, QualityStatus.DEGRADED, "accel_static", acq_age, rx_delay, "no_quat_fallback"
        )


def evaluate_front_scan(
    cone_ranges_m: Sequence[float],
    acquired_mono_s: Optional[float],
    now_mono_s: float,
    max_age_s: float = 2.0,
    range_min: float = 0.05,
    range_max: float = 12.0,
) -> ScanObservation:
    """S1-08 : un scan sans mesure valide dans le cône invalide l'observation (ne garde jamais l'ancienne)."""
    if acquired_mono_s is None:
        return ScanObservation(None, QualityStatus.UNKNOWN, None, "no_scan")
    age = float(now_mono_s) - float(acquired_mono_s)
    if age < 0.0 or age > max_age_s:
        return ScanObservation(None, QualityStatus.STALE, age, "scan_stale")
    valid = [r for r in cone_ranges_m if math.isfinite(r) and range_min < r < range_max]
    if not valid:
        return ScanObservation(None, QualityStatus.INVALID, age, "empty_cone_scan")
    return ScanObservation(min(valid), QualityStatus.VALID, age, "ok")


def evaluate_battery(
    voltage_v: Optional[float],
    acquired_mono_s: Optional[float],
    now_mono_s: float,
    max_age_s: float = 2.0,
) -> BatteryObservation:
    """ENE-01 / S1-08 : vérifie fraîcheur et validité de la tension ; ne fabrique jamais de % SOC."""
    if voltage_v is None or acquired_mono_s is None:
        return BatteryObservation(None, None, QualityStatus.UNKNOWN, None, "no_voltage")
    age = float(now_mono_s) - float(acquired_mono_s)
    if age < 0.0 or age > max_age_s:
        return BatteryObservation(None, None, QualityStatus.STALE, age, "voltage_stale")
    if not math.isfinite(voltage_v) or voltage_v <= 0.0 or voltage_v > 20.0:
        return BatteryObservation(None, None, QualityStatus.INVALID, age, f"implausible_v={voltage_v}")
    status = QualityStatus.VALID if voltage_v >= BATTERY_FLOOR_V else QualityStatus.DEGRADED
    reason = "ok" if status == QualityStatus.VALID else "below_floor"
    return BatteryObservation(float(voltage_v), None, status, age, reason)
