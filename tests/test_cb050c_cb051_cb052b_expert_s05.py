"""Tests TDD experts S05 : CB-050-C (PBIT bloquant), CB-051 (profils transactionnels), CB-052-B (deadlines)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.deadline_monitor import DeadlineMonitor, TimingStatus  # noqa: E402
from clawbot_safety.pbit_gate import PbitInputs, evaluate_pbit  # noqa: E402
from clawbot_safety.profile_transaction import ProfileTransactionManager, TaskProfile  # noqa: E402


def _healthy_pbit() -> PbitInputs:
    return PbitInputs(
        software_version_known=True,
        config_integrity_ok=True,
        mcu_link_ok=True,
        voltage_status="VALID",
        imu_status="DEGRADED",
        scan_status="VALID",
        arm_servos_all_measured=True,
        tf_coherent=True,
        disk_used_pct=72.0,
    )


def test_cb050c_pbit_refuses_unknown_or_failed_critical_inputs():
    assert evaluate_pbit(_healthy_pbit()).passed is True

    bad_arm = PbitInputs(**{**_healthy_pbit().__dict__, "arm_servos_all_measured": False})
    r1 = evaluate_pbit(bad_arm)
    assert r1.passed is False and "arm_6_servos_measured" in r1.failed_checks

    unk_volt = PbitInputs(**{**_healthy_pbit().__dict__, "voltage_status": "UNKNOWN"})
    r2 = evaluate_pbit(unk_volt)
    assert r2.passed is False and "voltage" in r2.unknown_checks


def test_cb051_transactional_profile_commits_or_rolls_back_to_safe():
    mgr = ProfileTransactionManager()
    ok = mgr.transition(
        TaskProfile.NAVIGATION,
        safety_allows=True,
        cancel_and_confirm_stop=lambda: True,
        release_resources=lambda _: True,
        activate_target=lambda _: True,
        verify_ready=lambda _: True,
    )
    assert ok.committed is True and mgr.active_profile == TaskProfile.NAVIGATION

    # Échec verify_ready -> rollback automatique vers SAFE_IDLE
    fail = mgr.transition(
        TaskProfile.MANIPULATION,
        safety_allows=True,
        cancel_and_confirm_stop=lambda: True,
        release_resources=lambda _: True,
        activate_target=lambda _: True,
        verify_ready=lambda _: False,
    )
    assert fail.committed is False
    assert fail.rolled_back_to_safe is True
    assert mgr.active_profile == TaskProfile.SAFE_IDLE


def test_cb052b_deadline_monitor_degrades_then_inhibits():
    mon = DeadlineMonitor(max_callback_ms=20.0, max_period_ms=75.0, inhibit_after_consecutive_misses=3)
    assert mon.record_tick(1.00, 5.0).status == TimingStatus.OK
    assert mon.record_tick(1.05, 25.0).status == TimingStatus.DEGRADED
    assert mon.record_tick(1.10, 30.0).status == TimingStatus.DEGRADED
    s3 = mon.record_tick(1.15, 136.2)
    assert s3.status == TimingStatus.INHIBIT
    assert s3.max_callback_ms == 136.2

    tok = mon.begin_callback()
    mon.end_callback("on_scan", tok)
    mon.record_publication(1.00)
    mon.record_publication(1.05)
    rep = mon.summary()
    assert rep["pub_interval_ms"]["p50_ms"] == 50.0
    assert "on_scan" in rep["callbacks"]
    assert rep["callbacks"]["on_scan"]["thread_cpu_ms"] is not None
    assert rep["instrumentation_overhead_ms"]["count"] == 1
