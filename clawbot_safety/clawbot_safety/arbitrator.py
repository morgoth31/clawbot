"""Arbitre réflexe S1 intégré — autorité unique câblée sur safety_core + proprioception (CB-040).

Traçabilité : S1-01, S1-02, S1-05, S1-07, S1-08, S1-09, INV-03, INV-04, INV-05, INV-07.
Élimine toute autorité de sécurité concurrente : `SafetyAuthority`, `ImuAttitudeEstimator`,
`evaluate_front_scan`, `evaluate_battery` et `ArmProprioception` pilotent directement `/cmd_vel_safe`.
"""
import json
import math
import sys
import time
from time import monotonic, perf_counter

import rclpy
from geometry_msgs.msg import Twist
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import Imu, LaserScan
from std_msgs.msg import Bool, Float32, Int32MultiArray, String
from std_srvs.srv import Trigger

from .arm_proprioception import ArmProprioception
from .base_proprioception import (
    ImuAttitudeEstimator,
    QualityStatus,
    evaluate_battery,
    evaluate_front_scan,
)
from .safety_core import GlobalState, SafetyAuthority, StopKind
from .thresholds import STALE_S

CMD_TIMEOUT_S = 0.5
ENTREES_PAR_DEFAUT = (
    ("teleop", "/cmd_vel/teleop", 100, 0.5),
    ("nav", "/cmd_vel/nav", 50, 0.5),
    ("skill", "/cmd_vel/skill", 40, 0.5),
)
FENETRE_MESURE_S = 10.0
GARDE_CALLBACK_MS = 20.0


def _lecture_seule():
    return ParameterDescriptor(read_only=True)


class Arbitrator(Node):
    """Nœud ROS 2 autorité unique de la base, câblé sur SafetyAuthority (BOOT_INHIBITED au démarrage)."""

    def __init__(self, context=None):
        super().__init__("safety_arbitrator", context=context)
        self._declarer_parametres()

        stale_s = float(self.get_parameter("stale_s").value)
        cmd_timeout_s = float(self.get_parameter("cmd_timeout_s").value)

        self.authority = SafetyAuthority(cmd_timeout_s=cmd_timeout_s, stale_s=stale_s)
        self.imu_est = ImuAttitudeEstimator(max_age_s=stale_s)
        self.arm_prop = ArmProprioception(max_age_s=1.5)

        self._last_scan_ranges = []
        self._last_scan_mono = None
        self._last_volt_v = None
        self._last_volt_mono = None
        self._last_imu = None
        self._estop_hw_active = False
        self._durees = []
        self.derniere_sortie = (0.0, 0.0, 0.0)
        self.etat = {
            "state": GlobalState.BOOT_INHIBITED.value,
            "source": None,
            "estop_latched": False,
            "reason": "BOOT_INHIBITED",
            "max_callback_ms": 0.0,
        }

        self.pub_safe = self.create_publisher(Twist, "/cmd_vel_safe", 10)
        self.pub_hold = self.create_publisher(Bool, "/safety/hold", 10)
        self.pub_state = self.create_publisher(String, "/safety/state", 10)

        for nom, entree in self._entrees.items():
            qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
            self.create_subscription(
                Twist, entree["topic"], lambda msg, n=nom: self._on_input(n, msg), qos
            )

        self.create_subscription(LaserScan, "/scan", self.on_scan, qos_profile_sensor_data)
        self.create_subscription(Float32, "/voltage", self.on_volt, 10)
        self.create_subscription(Imu, "/imu/data_raw", self.on_imu, 20)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self.on_arm, 10)

        qos_estop = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(Bool, "/safety/estop", self._on_estop, qos_estop)
        self.create_service(Trigger, "/safety/reset_estop", self._sur_reset_estop)

        self.create_timer(1.0 / float(self.get_parameter("publish_rate_hz").value), self.tick)

    def _declarer_parametres(self):
        d = _lecture_seule()
        self.declare_parameter("publish_rate_hz", 20.0, d)
        self.declare_parameter("stale_s", STALE_S, d)
        self.declare_parameter("cmd_timeout_s", CMD_TIMEOUT_S, d)
        self.declare_parameter("inputs.names", [n for n, *_ in ENTREES_PAR_DEFAUT], d)
        self._entrees = {}
        for nom, topic, priorite, timeout in ENTREES_PAR_DEFAUT:
            self.declare_parameter(f"inputs.{nom}.topic", topic, d)
            self.declare_parameter(f"inputs.{nom}.priority", priorite, d)
            self.declare_parameter(f"inputs.{nom}.timeout_s", timeout, d)
            self._entrees[nom] = {"topic": topic, "priority": priorite, "timeout_s": timeout}

    def _now_mono(self) -> float:
        return monotonic()

    def _noter_duree(self, debut: float) -> None:
        duree_ms = (perf_counter() - debut) * 1000.0
        now = self._now_mono()
        self._durees.append((now, duree_ms))
        while self._durees and now - self._durees[0][0] > FENETRE_MESURE_S:
            self._durees.pop(0)

    def max_callback_ms(self) -> float:
        return round(max((d for _, d in self._durees), default=0.0), 3)

    def _on_input(self, nom: str, msg: Twist) -> None:
        debut = perf_counter()
        cmd = (msg.linear.x, msg.linear.y, msg.angular.z)
        moving = any(abs(v) > 1e-6 for v in cmd)
        self.authority.submit_input(nom, cmd, now_mono=self._now_mono(), deadman=(nom == "teleop" and moving))
        self._noter_duree(debut)

    def _on_estop(self, msg: Bool) -> None:
        debut = perf_counter()
        self._estop_hw_active = bool(msg.data)
        if self._estop_hw_active:
            self.authority.request_stop(StopKind.SAFETY_LOCK, source="topic_estop", reason="estop_signal")
        self._noter_duree(debut)

    def _sur_reset_estop(self, _requete, reponse):
        # En production cible : authentification par enclave SROS2 dédiée opérateur T0
        rep = self.authority.reset_estop(
            requester="operator_local",
            hardware_clear=not self._estop_hw_active,
            sensors_healthy=self._sensors_healthy(self._now_mono()),
        )
        reponse.success = rep.accepted
        reponse.message = rep.reason
        return reponse

    def on_scan(self, msg: LaserScan) -> None:
        debut = perf_counter()
        vals = [
            r
            for i, r in enumerate(msg.ranges)
            if abs(msg.angle_min + msg.angle_increment * i) < math.radians(20)
            and msg.range_min < r < msg.range_max
        ]
        self._last_scan_ranges = vals
        self._last_scan_mono = self._now_mono()
        self._noter_duree(debut)

    def on_volt(self, msg: Float32) -> None:
        debut = perf_counter()
        self._last_volt_v = float(msg.data)
        self._last_volt_mono = self._now_mono()
        self._noter_duree(debut)

    def on_imu(self, msg: Imu) -> None:
        debut = perf_counter()
        now = self._now_mono()
        self._last_imu = {
            "quat": (msg.orientation.x, msg.orientation.y, msg.orientation.z, msg.orientation.w),
            "cov0": float(msg.orientation_covariance[0]) if len(msg.orientation_covariance) > 0 else -1.0,
            "accel": (msg.linear_acceleration.x, msg.linear_acceleration.y, msg.linear_acceleration.z),
            "acq": now,
            "rx": now,
        }
        self._noter_duree(debut)

    def on_arm(self, msg: Int32MultiArray) -> None:
        debut = perf_counter()
        now = self._now_mono()
        for idx, raw in enumerate(msg.data[:6], start=1):
            self.arm_prop.record_measured(idx, float(raw), acquired_mono_s=now, received_mono_s=now)
        self._noter_duree(debut)

    def _sensors_healthy(self, now: float) -> bool:
        scan = evaluate_front_scan(self._last_scan_ranges, self._last_scan_mono, now)
        batt = evaluate_battery(self._last_volt_v, self._last_volt_mono, now)
        return scan.status == QualityStatus.VALID and batt.status == QualityStatus.VALID

    def tick(self) -> None:
        debut = perf_counter()
        now = self._now_mono()

        scan = evaluate_front_scan(self._last_scan_ranges, self._last_scan_mono, now)
        batt = evaluate_battery(self._last_volt_v, self._last_volt_mono, now)
        arm_ok, _ = self.arm_prop.is_in_transport_envelope(now)
        s2 = self.arm_prop.get_servo_state(2, now)
        servo2_deg = s2.value_deg if s2.value_deg is not None else -1.0

        if self._last_imu is not None:
            att = self.imu_est.evaluate(
                self._last_imu["quat"],
                self._last_imu["cov0"],
                self._last_imu["accel"],
                self._last_imu["acq"],
                self._last_imu["rx"],
                now,
            )
            roll = att.roll_deg if att.roll_deg is not None else float("nan")
            pitch = att.pitch_deg if att.pitch_deg is not None else float("nan")
            age_imu = att.acquisition_age_s if att.acquisition_age_s is not None else 99.0
        else:
            roll, pitch, age_imu = float("nan"), float("nan"), 99.0

        dec = self.authority.step(
            now_mono=now,
            front_m=scan.front_m if scan.front_m is not None else float("nan"),
            roll=roll,
            pitch=pitch,
            servo2=servo2_deg,
            voltage_v=batt.voltage_v if batt.voltage_v is not None else float("nan"),
            age_scan_s=scan.acquisition_age_s if scan.acquisition_age_s is not None else 99.0,
            age_imu_s=age_imu,
            age_voltage_s=batt.acquisition_age_s if batt.acquisition_age_s is not None else 99.0,
            arm_at_rest=arm_ok,
        )

        out = Twist()
        out.linear.x, out.linear.y, out.angular.z = dec.cmd
        self.pub_safe.publish(out)
        self.pub_hold.publish(Bool(data=(dec.reason != "OK")))
        self.derniere_sortie = dec.cmd
        self._noter_duree(debut)

        self.etat = {
            "state": dec.state.value,
            "source": dec.source,
            "estop_latched": dec.estop_latched,
            "reason": dec.reason,
            "max_callback_ms": self.max_callback_ms(),
        }
        self.pub_state.publish(String(data=json.dumps(self.etat, sort_keys=True)))

    def on_shutdown(self) -> None:
        for _ in range(3):
            try:
                self.pub_safe.publish(Twist())
            except Exception:
                return
            time.sleep(0.02)


def main():
    rclpy.init(args=sys.argv[1:])
    node = Arbitrator()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.on_shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
    return 0
