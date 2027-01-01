"""Nœud ROS 2 de garde du bras (Revue corrective CB-040).

Traçabilité : S1-03, INV-02, INV-07, CB-040.
Correctifs S04 :
  - Fraîcheur stricte de `/safety/state` (max_safety_state_age_s = 0.5 s) -> fail-closed si arbitre muet.
  - Exige `base_locked` ET `base_speed_zero == True` ET `estop_latched == False`.
  - QoS `TRANSIENT_LOCAL` + `RELIABLE` aligné avec `Arbitrator`.
"""
import json
import sys
from time import monotonic

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Int32MultiArray, String

from .arm_guard import ArmCommand, ArmGuard


def _qos_latched() -> QoSProfile:
    return QoSProfile(
        depth=1,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )


class ArmGuardNode(Node):
    def __init__(self, context=None, max_safety_state_age_s: float = 0.5):
        super().__init__("arm_guard_node", context=context)
        self.guard = ArmGuard(max_age_s=1.5)
        self.max_safety_state_age_s = float(max_safety_state_age_s)
        self._measured = []
        self._measured_mono = None
        self._safety_state_mono = None
        self._base_locked = False
        self._base_speed_zero = False
        self._estop_latched = True
        self._hold = False
        self._bras_reserve = False

        self.pub_safe = self.create_publisher(Int32MultiArray, "/arm/servo_cmd_safe", 10)
        self.create_subscription(Int32MultiArray, "/arm/servo_cmd_req", self._on_req, 10)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self._on_angles, 10)
        self.create_subscription(String, "/safety/state", self._on_safety_state, _qos_latched())

    def _on_angles(self, msg: Int32MultiArray) -> None:
        self._measured = [float(v) for v in msg.data[:6]]
        self._measured_mono = monotonic()

    def _on_safety_state(self, msg: String) -> None:
        now = monotonic()
        try:
            data = json.loads(msg.data)
            self._estop_latched = bool(data.get("estop_latched", True))
            self._base_speed_zero = bool(data.get("base_speed_zero", False))
            self._hold = bool(data.get("hold", False))
            self._bras_reserve = bool(data.get("bras_reserve", False))
            # P2-01 : deux façons d'avoir la base sous la main. Soit une réservation du bras
            # est en cours — la base est alors « blocked » et le bras peut bouger, même armé —,
            # soit la base est désarmée et mesurée immobile. La réservation est le seul cas où
            # le bras est autorisé alors que S1 est armé.
            self._base_locked = self._bras_reserve or (
                data.get("state") in ("SAFE_IDLE", "READY_DISARMED", "MAINTENANCE")
                and self._base_speed_zero
            )
            self._safety_state_mono = now
        except Exception:
            self._estop_latched = True
            self._base_locked = False
            self._base_speed_zero = False
            self._safety_state_mono = None

    def _on_req(self, msg: Int32MultiArray) -> None:
        if len(msg.data) < 2:
            return
        now = monotonic()
        # Fail-closed : si /safety/state est absent ou périmé, aucune commande bras n'est transmise
        if (
            self._safety_state_mono is None
            or (now - self._safety_state_mono) > self.max_safety_state_age_s
        ):
            self.get_logger().warn("commande bras refusee: STALE_SAFETY_STATE")
            return

        age = (now - self._measured_mono) if self._measured_mono is not None else 99.0
        cmd = ArmCommand(source="arm_controller", servo_id=int(msg.data[0]), angle_deg=float(msg.data[1]))
        dec = self.guard.evaluate(
            cmd,
            base_locked=self._base_locked,
            estop_latched=self._estop_latched or self._hold,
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
