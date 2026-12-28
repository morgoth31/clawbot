"""PBIT passif bloquant l'armement S1 (CB-050-C / DIA-02 / V13).

Règle absolue : un PBIT incomplet ou contenant une donnée critique `UNKNOWN`
n'autorise JAMAIS le passage vers `READY_DISARMED` ni l'armement des actionneurs.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

MAX_DISK_USED_PCT = 90.0


@dataclass(frozen=True)
class PbitInputs:
    software_version_known: bool
    config_integrity_ok: bool
    mcu_link_ok: bool
    voltage_status: str          # VALID / DEGRADED / STALE / INVALID / UNKNOWN
    imu_status: str              # VALID / DEGRADED / STALE / INVALID / UNKNOWN
    scan_status: str             # VALID / STALE / INVALID / UNKNOWN
    arm_servos_all_measured: bool
    tf_coherent: bool
    disk_used_pct: Optional[float]


@dataclass(frozen=True)
class PbitReport:
    passed: bool
    failed_checks: Tuple[str, ...]
    unknown_checks: Tuple[str, ...]
    details: Dict[str, str]


def evaluate_pbit(inp: PbitInputs) -> PbitReport:
    failed: List[str] = []
    unknown: List[str] = []
    details: Dict[str, str] = {}

    def _bool_check(name: str, val: bool) -> None:
        details[name] = "PASS" if val else "FAIL"
        if not val:
            failed.append(name)

    def _status_check(name: str, status: str, allow_degraded: bool = False) -> None:
        st = (status or "UNKNOWN").upper()
        details[name] = st
        if st == "UNKNOWN":
            unknown.append(name)
        elif st == "VALID" or (allow_degraded and st == "DEGRADED"):
            return
        else:
            failed.append(f"{name}:{st}")

    _bool_check("software_version", inp.software_version_known)
    _bool_check("config_integrity", inp.config_integrity_ok)
    _bool_check("mcu_link_passive", inp.mcu_link_ok)
    _status_check("voltage", inp.voltage_status, allow_degraded=False)
    _status_check("imu", inp.imu_status, allow_degraded=True)
    _status_check("lidar_scan", inp.scan_status, allow_degraded=False)
    _bool_check("arm_6_servos_measured", inp.arm_servos_all_measured)
    _bool_check("tf_coherence", inp.tf_coherent)

    if inp.disk_used_pct is None:
        details["disk_margin"] = "UNKNOWN"
        unknown.append("disk_margin")
    elif inp.disk_used_pct >= MAX_DISK_USED_PCT:
        details["disk_margin"] = f"FAIL({inp.disk_used_pct:.1f}%)"
        failed.append(f"disk_full:{inp.disk_used_pct:.1f}%")
    else:
        details["disk_margin"] = f"PASS({inp.disk_used_pct:.1f}%)"

    passed = (len(failed) == 0) and (len(unknown) == 0)
    return PbitReport(
        passed=passed,
        failed_checks=tuple(failed),
        unknown_checks=tuple(unknown),
        details=details,
    )
