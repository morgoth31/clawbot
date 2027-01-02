#!/usr/bin/env python3
# Copyright 2026 Clawbot
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Recadre le scan : `/scan_brut` -> `/scan`, avec le cadre de l'URDF.

Le LiDAR de Gazebo publie son scan avec un cadre *scopé* — `clawbot/laser_link/lidar` —
alors que l'arbre TF du robot connaît `laser_link`. Le réflexe s'en moque : il ne lit que
les distances. SLAM Toolbox, non : il jette chaque scan avec « discarding message because
the queue is full », sans carte et sans erreur explicite, et un goal de navigation est
refusé faute de carte.

Même défaut pour l'IMU (`clawbot/base_footprint/imu`) : l'EKF la rejette sans s'arrêter, et le
cap de `/odom` reste à zéro pendant une rotation. `/imu_brut` -> `/imu/data_raw`, `imu_link`.

Ce nœud ne fait que réécrire le cadre. La géométrie, les distances et l'horodatage sont
recopiés tels quels.
"""
from __future__ import annotations

import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu, LaserScan

#: Cadre déclaré dans l'URDF, celui que connaissent TF, SLAM et Nav2.
CADRE = "laser_link"
CADRE_IMU = "imu_link"
#: Covariances diagonales de `/odom_raw`, identiques au pilote réel (`base_driver.py:349-353`).
#: Gazebo publie des zéros, que `robot_localization` remplace par 1e-9 : au premier pas de
#: vitesse, la distance de Mahalanobis dépasse `odom0_twist_rejection_threshold` (3.0) et
#: l'EKF rejette définitivement toutes les vitesses linéaires (`/odom` bloqué à x=0, y=0).
COVAR_TWIST_DIAG = (0.02, 0.02, 1e6, 1e6, 1e6, 0.05)
COVAR_POSE_DIAG = (1e6, 1e6, 1e6, 1e6, 1e6, 1e6)


def covarier_odom(source: Odometry) -> Odometry:
    """Copie l'odométrie brute en remplissant ses covariances comme le pilote réel."""
    copie = Odometry()
    copie.header = source.header
    copie.child_frame_id = source.child_frame_id
    copie.pose.pose = source.pose.pose
    copie.twist.twist = source.twist.twist
    pose_cov = [0.0] * 36
    twist_cov = [0.0] * 36
    for i, var in enumerate(COVAR_POSE_DIAG):
        pose_cov[i * 7] = float(var)
    for i, var in enumerate(COVAR_TWIST_DIAG):
        twist_cov[i * 7] = float(var)
    copie.pose.covariance = pose_cov
    copie.twist.covariance = twist_cov
    return copie


def recadrer(source: LaserScan, cadre: str = CADRE) -> LaserScan:
    """Rend une copie du scan avec un autre `frame_id`, tout le reste inchangé."""
    copie = LaserScan()
    copie.header.stamp = source.header.stamp
    copie.header.frame_id = cadre
    copie.angle_min = source.angle_min
    copie.angle_max = source.angle_max
    copie.angle_increment = source.angle_increment
    copie.time_increment = source.time_increment
    copie.scan_time = source.scan_time
    copie.range_min = source.range_min
    copie.range_max = source.range_max
    copie.ranges = list(source.ranges)
    copie.intensities = list(source.intensities)
    return copie


class ScanCadre(Node):
    """Réécrit le cadre du scan et le republie."""

    def __init__(self) -> None:
        super().__init__("scan_cadre")
        self.declare_parameter("source", "/scan_brut")
        self.declare_parameter("cible", "/scan")
        source = self.get_parameter("source").value
        cible = self.get_parameter("cible").value
        self.pub = self.create_publisher(LaserScan, cible, qos_profile_sensor_data)
        self.create_subscription(LaserScan, source, self._sur_scan, qos_profile_sensor_data)
        # Fiable, comme le pont et le pilote : un abonné fiable ignorerait un éditeur best-effort.
        self.pub_imu = self.create_publisher(Imu, "/imu/data_raw", 50)
        self.create_subscription(Imu, "/imu_brut", self._sur_imu, qos_profile_sensor_data)
        self.pub_odom = self.create_publisher(Odometry, "/odom_raw", 50)
        self.create_subscription(Odometry, "/odom_brut", self._sur_odom, 50)
        self.get_logger().info(f"scan recadré : {source} -> {cible} (cadre {CADRE})")

    def _sur_odom(self, msg: Odometry) -> None:
        self.pub_odom.publish(covarier_odom(msg))

    def _sur_imu(self, msg: Imu) -> None:
        msg.header.frame_id = CADRE_IMU
        self.pub_imu.publish(msg)

    def _sur_scan(self, msg: LaserScan) -> None:
        self.pub.publish(recadrer(msg))


def main() -> None:
    """Point d'entrée du nœud."""
    rclpy.init()
    noeud = ScanCadre()
    try:
        rclpy.spin(noeud)
    except KeyboardInterrupt:
        pass
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
