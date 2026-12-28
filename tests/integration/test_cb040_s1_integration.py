"""Tests d'intégration ROS 2 S1 (CB-040) — à exécuter EXCLUSIVEMENT dans le runner isolé E_READY (domaine 98/99).

Traçabilité : S1-01..09, INV-02..07, V01..V04, BDD-01, BDD-02, BDD-03.
Utilise des interfaces matérielles simulées ; aucun accès MCU ni actionneur physique.
"""
import json
import time

import pytest

rclpy = pytest.importorskip("rclpy")
from geometry_msgs.msg import Twist  # noqa: E402
from std_msgs.msg import Bool, Int32MultiArray, String  # noqa: E402
from std_srvs.srv import Trigger  # noqa: E402

from clawbot_safety.arbitrator import Arbitrator  # noqa: E402
from clawbot_safety.arm_guard_node import ArmGuardNode  # noqa: E402

pytestmark = pytest.mark.integration


def _spin_for(executor, duration_s: float = 0.25) -> None:
    end = time.monotonic() + duration_s
    while time.monotonic() < end:
        executor.spin_once(timeout_sec=0.02)


def test_cb040_arbitrator_boots_inhibited_and_latches_estop():
    """V02 / INV-05 : Arbitrator démarre en BOOT_INHIBITED, bloque tout mouvement et verrouille /safety/estop."""
    rclpy.init()
    try:
        arb = Arbitrator()
        probe = rclpy.create_node("cb040_probe")
        states = []
        safe_cmds = []
        probe.create_subscription(String, "/safety/state", lambda m: states.append(json.loads(m.data)), 10)
        probe.create_subscription(Twist, "/cmd_vel_safe", lambda m: safe_cmds.append(m), 10)
        pub_teleop = probe.create_publisher(Twist, "/cmd_vel/teleop", 10)
        pub_estop = probe.create_publisher(Bool, "/safety/estop", 10)

        exe = rclpy.executors.SingleThreadedExecutor()
        exe.add_node(arb)
        exe.add_node(probe)

        cmd = Twist()
        cmd.linear.x = 0.2
        pub_teleop.publish(cmd)
        _spin_for(exe, 0.25)

        assert states, "aucun /safety/state reçu"
        assert states[-1]["state"] == "BOOT_INHIBITED"
        assert all(abs(c.linear.x) < 1e-6 for c in safe_cmds)

        pub_estop.publish(Bool(data=True))
        _spin_for(exe, 0.25)
        assert states[-1]["estop_latched"] is True
        assert states[-1]["state"] == "FAULT_LATCHED"

        # Vérifier que /safety/reset_estop existe bien
        cli = probe.create_client(Trigger, "/safety/reset_estop")
        assert cli.wait_for_service(timeout_sec=1.0)

        arb.destroy_node()
        probe.destroy_node()
    finally:
        rclpy.try_shutdown()


def test_cb040_arm_guard_node_blocks_servo_when_base_unlocked_or_servo3_invalid():
    """V01 / V04 / INV-07 : ArmGuardNode bloque /arm/servo_cmd_req tant que base non verrouillée ou servo 3 = -1."""
    rclpy.init()
    try:
        guard = ArmGuardNode()
        probe = rclpy.create_node("cb040_arm_probe")
        forwarded = []
        probe.create_subscription(Int32MultiArray, "/arm/servo_cmd_safe", lambda m: forwarded.append(m.data), 10)
        pub_req = probe.create_publisher(Int32MultiArray, "/arm/servo_cmd_req", 10)
        pub_ang = probe.create_publisher(Int32MultiArray, "/arm/servo_angles", 10)
        pub_state = probe.create_publisher(String, "/safety/state", 10)

        exe = rclpy.executors.SingleThreadedExecutor()
        exe.add_node(guard)
        exe.add_node(probe)

        # Servo 3 invalide (-1), même base verrouillée -> refus
        pub_state.publish(String(data=json.dumps({"state": "SAFE_IDLE", "estop_latched": False})))
        pub_ang.publish(Int32MultiArray(data=[90, 180, -1, 0, 90, 149]))
        _spin_for(exe, 0.1)
        pub_req.publish(Int32MultiArray(data=[1, 95]))
        _spin_for(exe, 0.15)
        assert forwarded == []

        # 6 servos valides + base verrouillée -> autorisé
        pub_ang.publish(Int32MultiArray(data=[90, 180, 0, 0, 90, 149]))
        _spin_for(exe, 0.1)
        pub_req.publish(Int32MultiArray(data=[1, 95]))
        _spin_for(exe, 0.15)
        assert len(forwarded) == 1 and list(forwarded[0]) == [1, 95]

        guard.destroy_node()
        probe.destroy_node()
    finally:
        rclpy.try_shutdown()
