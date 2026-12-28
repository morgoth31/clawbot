"""Nœud ROS 2 de garde du bras (CB-040) : filtre `/arm/servo_cmd_req` -> `/arm/servo_cmd_safe`.

Traçabilité : S1-03, INV-02, INV-07, CB-040.
"""
import json
import sys
from time import monotonic

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Int32MultiArray, String

from .arm_guard import ArmCommand, ArmGuard


class ArmGuardNode(Node):
    def __init__(self, context=None):
        super().__init__("arm_guard_node", context=context)
        self.guard = ArmGuard(max_age_s=1.5)
        self._measured = []
        self._measured_mono = None
        self._base_locked = False
        self._estop_latched = True  # Conservateur au boot tant que /safety/state non reçu

        self.pub_safe = self.create_publisher(Int32MultiArray, "/arm/servo_cmd_safe", 10)
        self.create_subscription(Int32MultiArray, "/arm/servo_cmd_req", self._on_req, 10)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self._on_angles, 10)
        self.create_subscription(String, "/safety/state", self._on_safety_state, 10)

    def _on_angles(self, msg: Int32MultiArray) -> None:
        self._measured = [float(v) for v in msg.data[:6]]
        self._measured_mono = monotonic()

    def _on_safety_state(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
            self._estop_latched = bool(data.get("estop_latched", True))
            self._base_locked = data.get("state") in ("SAFE_IDLE", "READY_DISARMED", "MAINTENANCE")
        except Exception:
            self._estop_latched = True
            self._base_locked = False

    def _on_req(self, msg: Int32MultiArray) -> None:
        if len(msg.data) < 2:
            return
        age = (monotonic() - self._measured_mono) if self._measured_mono is not None else 99.0
        cmd = ArmCommand(source="arm_controller", servo_id=int(msg.data[0]), angle_deg=float(msg.data[1]))
        dec = self.guard.evaluate(
            cmd,
            base_locked=self._base_locked,
            estop_latched=self._estop_latched,
            measured_angles=self._measured,
            measured_age_s=age,
        )
        if dec.allowed:
            self.pub_safe.publish(msg)
        else:
            self.get_logger().warn(f"commande bras refusee par ArmGuard: {dec.reason}")


def main():
    rclpy.init(args=sys.argv[1:])
    node = ArmGuardNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    return 0
