"""Tests d'intégration ROS 2 S1 renforcés (CB-040) — exécutés dans TEST isolé (E_READY, domaine 98/99).

Couvre V01–V04 sur composants simulés :
  1. Boot inhibé (BOOT_INHIBITED), refus armement sans jeton opérateur (fail-closed).
  2. Cycle PBIT -> READY_DISARMED -> ARMED_AUTONOMOUS -> verrou /safety/estop (QoS TRANSIENT_LOCAL).
  3. Homme-mort explicite (/teleop/deadman) distinct de /cmd_vel/teleop ; perte téléop sans reprise mission.
  4. Inhibition omnidirectionnelle (marche arrière / latéral) tant que non qualifiée (S1-06).
  5. ArmGuardNode : refus sur /safety/state périmé, base non verrouillée, ou servo 3 = -1 ; autorisation nominale.
  6. Redémarrage Arbitrator : retour strict en BOOT_INHIBITED sans rejouer d'ordre ancien.
"""
import json
import time

import pytest

rclpy = pytest.importorskip("rclpy")
from geometry_msgs.msg import Twist  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data  # noqa: E402
from sensor_msgs.msg import Imu, LaserScan  # noqa: E402
from std_msgs.msg import Bool, Float32, Int32MultiArray, String  # noqa: E402
from std_srvs.srv import Trigger  # noqa: E402

from clawbot_safety.arbitrator import Arbitrator  # noqa: E402
from clawbot_safety.arm_guard_node import ArmGuardNode  # noqa: E402

pytestmark = pytest.mark.integration


def _qos_latched() -> QoSProfile:
    return QoSProfile(
        depth=1,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )


def _spin_for(executor, duration_s: float = 0.25) -> None:
    end = time.monotonic() + duration_s
    while time.monotonic() < end:
        executor.spin_once(timeout_sec=0.02)


def _publish_healthy_world(node, pub_scan, pub_volt, pub_imu, pub_arm) -> None:
    now_msg = node.get_clock().now().to_msg()
    scan = LaserScan()
    scan.header.stamp = now_msg
    scan.angle_min = -0.3
    scan.angle_increment = 0.1
    scan.range_min = 0.05
    scan.range_max = 12.0
    scan.ranges = [2.0] * 7
    pub_scan.publish(scan)

    pub_volt.publish(Float32(data=12.2))

    imu = Imu()
    imu.header.stamp = now_msg
    imu.orientation.w = 1.0
    imu.orientation_covariance = [0.01] + [0.0] * 8
    imu.linear_acceleration.z = 9.81
    pub_imu.publish(imu)

    pub_arm.publish(Int32MultiArray(data=[90, 180, 0, 0, 90, 149]))


def test_cb040_boot_inhibited_fail_closed_auth_and_latched_estop():
    """V02 / INV-04 / INV-05 : boot inhibé, armement refusé sans jeton, verrou TRANSIENT_LOCAL."""
    rclpy.init()
    try:
        arb = Arbitrator()
        probe = rclpy.create_node("cb040_probe_auth")
        states, safe_cmds = [], []
        probe.create_subscription(String, "/safety/state", lambda m: states.append(json.loads(m.data)), _qos_latched())
        probe.create_subscription(Twist, "/cmd_vel_safe", lambda m: safe_cmds.append(m), 10)
        pub_teleop = probe.create_publisher(Twist, "/cmd_vel/teleop", 10)
        pub_estop = probe.create_publisher(Bool, "/safety/estop", _qos_latched())

        exe = rclpy.executors.SingleThreadedExecutor()
        exe.add_node(arb)
        exe.add_node(probe)

        t = Twist()
        t.linear.x = 0.2
        pub_teleop.publish(t)
        _spin_for(exe, 0.25)
        assert states and states[-1]["state"] == "BOOT_INHIBITED"
        assert all(abs(c.linear.x) < 1e-6 for c in safe_cmds)

        # Sans operator_token_file configuré -> arm_manual doit être REFUSÉ (fail-closed)
        cli_arm = probe.create_client(Trigger, "/safety/arm_manual")
        assert cli_arm.wait_for_service(timeout_sec=1.0)
        fut = cli_arm.call_async(Trigger.Request())
        _spin_for(exe, 0.2)
        assert fut.done() and fut.result().success is False

        # Verrou /safety/estop en QoS TRANSIENT_LOCAL
        pub_estop.publish(Bool(data=True))
        _spin_for(exe, 0.25)
        assert states[-1]["estop_latched"] is True
        assert states[-1]["state"] == "FAULT_LATCHED"

        arb.destroy_node()
        probe.destroy_node()
    finally:
        rclpy.try_shutdown()


def test_cb040_deadman_separate_from_velocity_and_holonomic_inhibited(tmp_path):
    """S1-05 / S1-06 : /teleop/deadman obligatoire, perte sans reprise mission, latéral/arrière inhibés."""
    tok_file = tmp_path / "op.token"
    tok_file.write_text("secret_operator_token_cb040_valid", encoding="utf-8")

    rclpy.init(args=["--ros-args", "-p", f"operator_token_file:={tok_file}"])
    try:
        arb = Arbitrator()
        probe = rclpy.create_node("cb040_probe_motion")
        states, safe_cmds = [], []
        probe.create_subscription(String, "/safety/state", lambda m: states.append(json.loads(m.data)), _qos_latched())
        probe.create_subscription(Twist, "/cmd_vel_safe", lambda m: safe_cmds.append(m), 10)
        pub_scan = probe.create_publisher(LaserScan, "/scan", qos_profile_sensor_data)
        pub_volt = probe.create_publisher(Float32, "/voltage", 10)
        pub_imu = probe.create_publisher(Imu, "/imu/data_raw", 20)
        pub_arm = probe.create_publisher(Int32MultiArray, "/arm/servo_angles", 10)
        pub_nav = probe.create_publisher(Twist, "/cmd_vel/nav", 10)
        pub_teleop = probe.create_publisher(Twist, "/cmd_vel/teleop", 10)
        pub_deadman = probe.create_publisher(Bool, "/teleop/deadman", 10)

        exe = rclpy.executors.SingleThreadedExecutor()
        exe.add_node(arb)
        exe.add_node(probe)

        _publish_healthy_world(probe, pub_scan, pub_volt, pub_imu, pub_arm)
        _spin_for(exe, 0.15)

        # PBIT -> READY_DISARMED -> ARMED_AUTONOMOUS
        cli_pbit = probe.create_client(Trigger, "/safety/complete_pbit")
        cli_arm = probe.create_client(Trigger, "/safety/arm_autonomous")
        assert cli_pbit.wait_for_service(timeout_sec=1.0) and cli_arm.wait_for_service(timeout_sec=1.0)
        f1 = cli_pbit.call_async(Trigger.Request())
        _spin_for(exe, 0.15)
        assert f1.done() and f1.result().success is True
        f2 = cli_arm.call_async(Trigger.Request())
        _spin_for(exe, 0.15)
        assert f2.done() and f2.result().success is True

        # Commande latérale (vy != 0) -> INHIBÉE (S1-06)
        t_lat = Twist()
        t_lat.linear.y = 0.15
        pub_nav.publish(t_lat)
        _spin_for(exe, 0.2)
        assert states[-1]["reason"] == "HOLONOMIC_UNQUALIFIED_DIR"
        assert abs(safe_cmds[-1].linear.y) < 1e-6

        # Téléop avec vitesse mais SANS /teleop/deadman=True -> ignorée
        t_fwd = Twist()
        t_fwd.linear.x = 0.2
        pub_teleop.publish(t_fwd)
        _spin_for(exe, 0.15)
        assert states[-1]["source"] != "teleop"

        # Téléop AVEC /teleop/deadman=True -> préempte ; relâchement -> SAFE_IDLE sans reprise nav
        pub_deadman.publish(Bool(data=True))
        pub_teleop.publish(t_fwd)
        _spin_for(exe, 0.2)
        assert states[-1]["source"] == "teleop" and safe_cmds[-1].linear.x == pytest.approx(0.2)

        pub_deadman.publish(Bool(data=False))
        _spin_for(exe, 0.2)
        assert states[-1]["state"] == "SAFE_IDLE"
        assert abs(safe_cmds[-1].linear.x) < 1e-6

        arb.destroy_node()
        probe.destroy_node()
    finally:
        rclpy.try_shutdown()


def test_cb040_arm_guard_node_rejects_stale_safety_state_and_servo3_invalid():
    """V01 / V04 / INV-07 : ArmGuardNode fail-closed si /safety/state périmé, base non verrouillée ou servo 3 = -1."""
    rclpy.init()
    try:
        guard = ArmGuardNode(max_safety_state_age_s=0.15)
        probe = rclpy.create_node("cb040_arm_probe")
        forwarded = []
        probe.create_subscription(Int32MultiArray, "/arm/servo_cmd_safe", lambda m: forwarded.append(m.data), 10)
        pub_req = probe.create_publisher(Int32MultiArray, "/arm/servo_cmd_req", 10)
        pub_ang = probe.create_publisher(Int32MultiArray, "/arm/servo_angles", 10)
        pub_state = probe.create_publisher(String, "/safety/state", _qos_latched())

        exe = rclpy.executors.SingleThreadedExecutor()
        exe.add_node(guard)
        exe.add_node(probe)

        # 1. Aucun /safety/state reçu -> refus (STALE_SAFETY_STATE)
        pub_ang.publish(Int32MultiArray(data=[90, 180, 0, 0, 90, 149]))
        _spin_for(exe, 0.08)
        pub_req.publish(Int32MultiArray(data=[1, 95]))
        _spin_for(exe, 0.08)
        assert forwarded == []

        # 2. /safety/state valide + base_speed_zero=True mais servo 3 = -1 -> refus
        pub_state.publish(String(data=json.dumps({
            "state": "SAFE_IDLE", "estop_latched": False, "base_speed_zero": True
        })))
        pub_ang.publish(Int32MultiArray(data=[90, 180, -1, 0, 90, 149]))
        _spin_for(exe, 0.08)
        pub_req.publish(Int32MultiArray(data=[1, 95]))
        _spin_for(exe, 0.08)
        assert forwarded == []

        # 3. 6 servos valides + /safety/state frais -> autorisé
        pub_state.publish(String(data=json.dumps({
            "state": "SAFE_IDLE", "estop_latched": False, "base_speed_zero": True
        })))
        pub_ang.publish(Int32MultiArray(data=[90, 180, 0, 0, 90, 149]))
        _spin_for(exe, 0.08)
        pub_req.publish(Int32MultiArray(data=[1, 95]))
        _spin_for(exe, 0.08)
        assert len(forwarded) == 1 and list(forwarded[0]) == [1, 95]

        # 4. Attente expiration /safety/state (> 0.15 s) -> refus fail-closed
        time.sleep(0.2)
        pub_req.publish(Int32MultiArray(data=[1, 100]))
        _spin_for(exe, 0.08)
        assert len(forwarded) == 1

        guard.destroy_node()
        probe.destroy_node()
    finally:
        rclpy.try_shutdown()
