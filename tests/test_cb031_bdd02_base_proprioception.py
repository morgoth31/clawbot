"""Tests TDD & BDD-02 pour CB-031 : IMU, batterie et LiDAR (fraîcheur acquisition vs réception)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.base_proprioception import (  # noqa: E402
    ImuAttitudeEstimator,
    QualityStatus,
    evaluate_battery,
    evaluate_front_scan,
)


def test_identity_quaternion_is_valid_when_covariance_non_negative():
    """Règle S03 : un quaternion identité (0,0,0,1) avec covariance >= 0 est VALIDE (robot à plat)."""
    est = ImuAttitudeEstimator(max_age_s=2.0, max_rx_delay_s=0.5)
    res = est.evaluate(
        quat_xyzw=(0.0, 0.0, 0.0, 1.0),
        orientation_cov0=0.01,
        accel_xyz=(0.0, 0.0, 9.81),
        acquired_mono_s=10.0,
        received_mono_s=10.02,
        now_mono_s=10.05,
    )
    assert res.status == QualityStatus.VALID
    assert res.source == "quaternion"
    assert res.roll_deg == 0.0 and res.pitch_deg == 0.0


def test_bdd02_unavailable_quaternion_uses_static_accel_or_unknown_under_dynamic_accel():
    """BDD-02 / S1-07 : cov[0]=-1 -> repli accéléro statique (DEGRADED) ou UNKNOWN sous accélération dynamique."""
    est = ImuAttitudeEstimator()
    # Statique incliné
    r_stat = est.evaluate(
        quat_xyzw=(0.0, 0.0, 0.0, 1.0),
        orientation_cov0=-1.0,
        accel_xyz=(0.0, 1.7, 9.66),
        acquired_mono_s=10.0,
        received_mono_s=10.01,
        now_mono_s=10.05,
    )
    assert r_stat.status == QualityStatus.DEGRADED
    assert r_stat.roll_deg is not None and abs(r_stat.roll_deg - 10.0) < 0.5

    # Accélération dynamique forte (|a| = 14 m/s^2) -> UNKNOWN explicite
    r_dyn = est.evaluate(
        quat_xyzw=(0.0, 0.0, 0.0, 1.0),
        orientation_cov0=-1.0,
        accel_xyz=(10.0, 0.0, 9.81),
        acquired_mono_s=10.0,
        received_mono_s=10.01,
        now_mono_s=10.05,
    )
    assert r_dyn.status == QualityStatus.UNKNOWN
    assert r_dyn.roll_deg is None


def test_bdd02_acquisition_age_vs_reception_delay_and_empty_scan():
    """S1-08 : distingue âge d'acquisition et délai de réception ; scan vide invalide la mesure."""
    est = ImuAttitudeEstimator(max_age_s=2.0, max_rx_delay_s=0.5)
    # Acquis il y a 0.8 s (< max_age), mais arrivé avec 0.8 s de retard (> max_rx_delay)
    r_rx = est.evaluate(
        quat_xyzw=(0.0, 0.0, 0.0, 1.0),
        orientation_cov0=0.01,
        accel_xyz=(0.0, 0.0, 9.81),
        acquired_mono_s=10.0,
        received_mono_s=10.8,
        now_mono_s=10.85,
    )
    assert r_rx.status == QualityStatus.STALE
    assert r_rx.reason == "imu_rx_delayed"

    # Scan vide dans le cône -> INVALID (ne conserve pas une vieille valeur)
    s_empty = evaluate_front_scan([float("inf"), float("nan"), 0.0], acquired_mono_s=10.0, now_mono_s=10.1)
    assert s_empty.status == QualityStatus.INVALID
    assert s_empty.front_m is None


def test_battery_freshness_and_never_invents_soc():
    """ENE-01 / S1-08 : vérifie fraîcheur tension et soc_pct reste None sans BMS."""
    b_ok = evaluate_battery(12.1, acquired_mono_s=10.0, now_mono_s=10.2)
    assert b_ok.status == QualityStatus.VALID
    assert b_ok.soc_pct is None

    b_stale = evaluate_battery(12.1, acquired_mono_s=10.0, now_mono_s=15.0)
    assert b_stale.status == QualityStatus.STALE

    b_none = evaluate_battery(None, acquired_mono_s=None, now_mono_s=10.0)
    assert b_none.status == QualityStatus.UNKNOWN
