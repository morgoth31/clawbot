#!/usr/bin/env python3
"""Enregistreur de trace de navigation à 5 Hz (Étape 1 — diagnostic régression Nav2/S1).

Enregistre en JSONL (une ligne par échantillon à 5 Hz) :
  - pose Gazebo (`ign model -m clawbot -p`, lue dans un fil dédié pour ne pas bloquer ROS)
  - `/odom` (pose + vitesse)
  - TF `map -> odom` et `map -> base_link`
  - `/cmd_vel/nav` et `/cmd_vel_safe`
  - état S1 (`/safety/state`, `/safety/hold`)

Usage :
  python3 scripts/tests_sim/trace_nav.py /chemin/vers/trace.jsonl
"""
from __future__ import annotations

import json
import math
import re
import signal
import subprocess
import sys
import threading
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from std_msgs.msg import Bool, String
from tf2_ros import Buffer, TransformException, TransformListener

_NOMBRE = r"(-?[\d.]+(?:e-?\d+)?)"


def _yaw_from_quat(q) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                      1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def _lire_pose_gazebo() -> list[float] | None:
    try:
        sortie = subprocess.run(
            ["ign", "model", "-m", "clawbot", "-p"],
            capture_output=True, text=True, timeout=3, check=False,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    v = re.findall(rf"\[{_NOMBRE} {_NOMBRE} {_NOMBRE}\]", sortie)
    if len(v) < 2:
        return None
    return [round(float(v[0][0]), 4), round(float(v[0][1]), 4), round(float(v[1][2]), 4)]


class TraceNav(Node):
    def __init__(self, fichier_sortie: str) -> None:
        super().__init__("trace_nav")
        self._fp = open(fichier_sortie, "w", encoding="utf-8")
        self._odom: dict | None = None
        self._odom_raw: dict | None = None
        self._cmd_nav: list[float] | None = None
        self._cmd_safe: list[float] | None = None
        self._s1_state: str = ""
        self._s1_hold: bool | None = None
        self._gz_pose: list[float] | None = None
        self._gz_lock = threading.Lock()
        self._stop_evt = threading.Event()

        self._tf_buf = Buffer()
        self._tf_listener = TransformListener(self._tf_buf, self)

        qos_latched = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(Odometry, "/odom", self._on_odom, 20)
        self.create_subscription(Odometry, "/odom_raw", self._on_odom_raw, 20)
        self.create_subscription(Twist, "/cmd_vel/nav", self._on_cmd_nav, 20)
        self.create_subscription(Twist, "/cmd_vel_safe", self._on_cmd_safe, 20)
        self.create_subscription(String, "/safety/state", self._on_state, qos_latched)
        self.create_subscription(Bool, "/safety/hold", self._on_hold, qos_latched)

        self._gz_thread = threading.Thread(target=self._boucle_gazebo, daemon=True)
        self._gz_thread.start()
        self.create_timer(0.2, self._echantillonner)

    def _boucle_gazebo(self) -> None:
        while not self._stop_evt.is_set():
            p = _lire_pose_gazebo()
            if p is not None:
                with self._gz_lock:
                    self._gz_pose = p
            self._stop_evt.wait(0.5)

    def _on_odom_raw(self, msg: Odometry) -> None:
        p = msg.pose.pose.position
        tw = msg.twist.twist
        self._odom_raw = {
            "x": round(p.x, 4), "y": round(p.y, 4),
            "vx": round(tw.linear.x, 4), "vy": round(tw.linear.y, 4),
            "cov0": round(float(msg.twist.covariance[0]), 4),
        }

    def _on_odom(self, msg: Odometry) -> None:
        p = msg.pose.pose.position
        yaw = _yaw_from_quat(msg.pose.pose.orientation)
        tw = msg.twist.twist
        self._odom = {
            "x": round(p.x, 4), "y": round(p.y, 4), "yaw": round(yaw, 4),
            "vx": round(tw.linear.x, 4), "vy": round(tw.linear.y, 4),
            "wz": round(tw.angular.z, 4),
        }

    def _on_cmd_nav(self, msg: Twist) -> None:
        self._cmd_nav = [round(msg.linear.x, 4), round(msg.linear.y, 4), round(msg.angular.z, 4)]

    def _on_cmd_safe(self, msg: Twist) -> None:
        self._cmd_safe = [round(msg.linear.x, 4), round(msg.linear.y, 4), round(msg.angular.z, 4)]

    def _on_state(self, msg: String) -> None:
        self._s1_state = msg.data

    def _on_hold(self, msg: Bool) -> None:
        self._s1_hold = bool(msg.data)

    def _tf_xyyaw(self, cible: str, source: str) -> list[float] | None:
        try:
            tf = self._tf_buf.lookup_transform(cible, source, Time())
        except TransformException:
            return None
        t = tf.transform.translation
        yaw = _yaw_from_quat(tf.transform.rotation)
        return [round(t.x, 4), round(t.y, 4), round(yaw, 4)]

    def _echantillonner(self) -> None:
        with self._gz_lock:
            gz = list(self._gz_pose) if self._gz_pose is not None else None
        now_sim = self.get_clock().now().nanoseconds * 1e-9
        ligne = {
            "t_wall": round(time.time(), 3),
            "t_sim": round(now_sim, 3),
            "gazebo": gz,
            "odom_raw": self._odom_raw,
            "odom": self._odom,
            "map_odom": self._tf_xyyaw("map", "odom"),
            "map_base": self._tf_xyyaw("map", "base_link"),
            "cmd_vel_nav": self._cmd_nav,
            "cmd_vel_safe": self._cmd_safe,
            "s1_hold": self._s1_hold,
            "s1_state": self._s1_state[:120],
        }
        self._fp.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        self._fp.flush()

    def fermer(self) -> None:
        self._stop_evt.set()
        self._fp.close()


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: trace_nav.py <sortie.jsonl>", file=sys.stderr)
        return 2
    rclpy.init()
    noeud = TraceNav(sys.argv[1])
    arret = False

    def _stopper(_sig, _frame):
        nonlocal arret
        arret = True

    signal.signal(signal.SIGINT, _stopper)
    signal.signal(signal.SIGTERM, _stopper)
    try:
        while rclpy.ok() and not arret:
            rclpy.spin_once(noeud, timeout_sec=0.05)
    finally:
        noeud.fermer()
        noeud.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
