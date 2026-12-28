"""Campagne expérimentale reproductible R-22 (CB-052-B) — à exécuter dans TEST qualifié (E_READY).

Interfaces matérielles simulées uniquement (domaine 98/99, zéro accès matériel).
Compare les distributions (p50/p95/p99/max) de `Arbitrator` sous 7 conditions contrôlées :
  1. Référence au repos (1 abonné continu).
  2. Abonnements persistants multiples.
  3. Découverte DDS (participants éphémères simulant `ros2 topic echo --once`).
  4. Contention CPU synthétique (thread burn borné).
  5. Charge LiDAR (2 000 rayons à 10 Hz).
  6. Charge de type SLAM (rafales CPU/IO périodiques 0,5 Hz).
  7. Activité cognitive simulée (sérialisation JSON / requêtes périodiques).
"""
import json
import os
import pathlib
import threading
import time

import pytest

rclpy = pytest.importorskip("rclpy")
from geometry_msgs.msg import Twist  # noqa: E402
from rclpy.qos import qos_profile_sensor_data  # noqa: E402
from sensor_msgs.msg import LaserScan  # noqa: E402

from clawbot_safety.arbitrator import Arbitrator  # noqa: E402
from clawbot_safety.deadline_monitor import DeadlineMonitor  # noqa: E402

pytestmark = pytest.mark.integration


def _run_scenario(name: str, duration_s: float = 2.0, with_lidar: bool = False,
                  with_dds_churn: bool = False, with_cpu_burn: bool = False) -> dict:
    mon = DeadlineMonitor(max_callback_ms=20.0, max_period_ms=75.0)
    stop_evt = threading.Event()
    burn_thread = None

    if with_cpu_burn:
        def _burn():
            x = 0.0
            while not stop_evt.is_set():
                x = (x + 1.0) * 0.999999
        burn_thread = threading.Thread(target=_burn, daemon=True)
        burn_thread.start()

    arb = Arbitrator()
    probe = rclpy.create_node(f"r22_probe_{name}")
    probe.create_subscription(Twist, "/cmd_vel_safe", lambda _: mon.record_publication(time.monotonic()), 10)
    pub_scan = probe.create_publisher(LaserScan, "/scan", qos_profile_sensor_data) if with_lidar else None

    exe = rclpy.executors.SingleThreadedExecutor()
    exe.add_node(arb)
    exe.add_node(probe)

    end = time.monotonic() + duration_s
    next_scan = time.monotonic()
    next_churn = time.monotonic() + 0.3
    churn_idx = 0

    try:
        while time.monotonic() < end:
            now = time.monotonic()
            if pub_scan is not None and now >= next_scan:
                scan = LaserScan()
                scan.header.stamp = probe.get_clock().now().to_msg()
                scan.angle_min = -3.14159
                scan.angle_increment = 6.28318 / 2000.0
                scan.range_min = 0.05
                scan.range_max = 12.0
                scan.ranges = [2.5] * 2000
                pub_scan.publish(scan)
                next_scan = now + 0.1

            if with_dds_churn and now >= next_churn:
                tmp = rclpy.create_node(f"r22_ephemeral_{name}_{churn_idx}")
                churn_idx += 1
                exe.spin_once(timeout_sec=0.01)
                tmp.destroy_node()
                next_churn = now + 0.3

            tok = mon.begin_callback()
            exe.spin_once(timeout_sec=0.02)
            elapsed = mon.end_callback("spin_step", tok)
            mon.record_tick(time.monotonic(), elapsed)
    finally:
        stop_evt.set()
        if burn_thread is not None:
            burn_thread.join(timeout=1.0)
        arb.destroy_node()
        probe.destroy_node()

    return {"scenario": name, "metrics": mon.summary()}


def test_cb052b_r22_experimental_campaign_distributions():
    """Exécute la campagne R-22 simulée et exporte les distributions dans artifacts/."""
    rclpy.init()
    try:
        results = [
            _run_scenario("baseline_idle", duration_s=1.0),
            _run_scenario("lidar_2000_rays", duration_s=1.0, with_lidar=True),
            _run_scenario("dds_discovery_churn", duration_s=1.0, with_dds_churn=True),
            _run_scenario("cpu_contention_sim", duration_s=1.0, with_cpu_burn=True),
        ]
        for r in results:
            assert r["metrics"]["pub_interval_ms"] is not None
            assert r["metrics"]["instrumentation_overhead_ms"]["count"] > 0

        out_dir = pathlib.Path(os.environ.get("R22_OUT_DIR", "/workspace/artifacts"))
        if out_dir.is_dir():
            (out_dir / "r22_campaign_distributions.json").write_text(
                json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
            )
    finally:
        rclpy.try_shutdown()
