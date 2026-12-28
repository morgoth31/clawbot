"""Tests TDD pour CB-034 (Robot State Manager) et CB-035 (Autodiagnostic Hermes)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.robot_state_manager import AutoDiagnosticEngine, RobotStateSnapshot  # noqa: E402


def test_rsm_mcp_snapshot_contains_all_required_domains():
    snap = RobotStateSnapshot(
        timestamp_mono_s=100.0,
        contract_version="1.0",
        software_versions={"clawbot": "94eea8f"},
        system_health={"status": "DEGRADED"},
        mcu_state={"connected": True},
        sensors_state={"imu": {"status": "UNKNOWN", "reason": "cov0=-1"}},
        actuators_measured={"servos": {3: {"status": "INVALID", "reason": "raw=-1"}}},
        energy_state={"voltage_v": 12.0, "soc_pct": None},
        localization_state={"map_version": None, "status": "UNKNOWN"},
        safety_state={"global_state": "BOOT_INHIBITED", "estop_latched": False},
        current_mission=None,
        available_capabilities=["diagnostics"],
        unavailable_capabilities={"arm": "servo_3_INVALID", "navigation": "ARM_NOT_AT_REST"},
        data_validity={"imu": "UNKNOWN", "servo_3": "INVALID"},
    )
    mcp = snap.to_mcp_snapshot()
    for key in (
        "contract_version", "timestamp_mono_s", "software_versions", "system_health",
        "mcu_state", "sensors_state", "actuators_measured", "energy_state",
        "localization_state", "safety_state", "current_mission",
        "available_capabilities", "unavailable_capabilities", "data_validity",
    ):
        assert key in mcp


def test_autodiagnostic_separates_facts_from_hypotheses_and_executes_no_side_effects():
    snap = RobotStateSnapshot(
        timestamp_mono_s=100.0,
        contract_version="1.0",
        software_versions={"clawbot": "94eea8f"},
        system_health={"status": "DEGRADED"},
        mcu_state={"connected": True},
        sensors_state={"imu": {"status": "UNKNOWN", "reason": "cov0=-1"}},
        actuators_measured={"servos": {3: {"status": "INVALID", "reason": "raw=-1"}}},
        energy_state={"voltage_v": 12.0, "soc_pct": None},
        localization_state={"status": "UNKNOWN"},
        safety_state={"global_state": "BOOT_INHIBITED", "estop_latched": False},
        current_mission=None,
        available_capabilities=["diagnostics"],
        unavailable_capabilities={"arm": "servo_3_INVALID"},
        data_validity={"imu": "UNKNOWN", "servo_3": "INVALID"},
    )
    reports = AutoDiagnosticEngine().analyze(snap)
    assert len(reports) == 2
    ids = {r.anomaly_id for r in reports}
    assert "DIAG-ARM-3" in ids and "DIAG-IMU-ATTITUDE" in ids
    for r in reports:
        assert r.observed_facts and r.hypotheses
        assert r.side_effects_executed == []
        assert r.ticket_draft["categorie_evolution"] == "D"
