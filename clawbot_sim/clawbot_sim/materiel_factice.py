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
"""Matériel factice : tient lieu de Gazebo en mode `hil`.

Le mode `hil` de la V3 (§8) fait tourner les nœuds du robot — S1, réflexes, exécutif —
sans pilote matériel : la source des capteurs et des moteurs est ailleurs. En atelier,
cette source est Gazebo sur la station ; ici, c'est ce nœud. Il publie exactement ce que
la chaîne attend d'un backend, et rien de plus :

  /clock            horloge de simulation (les autres nœuds tournent en `use_sim_time`)
  /odom             odométrie intégrée depuis /cmd_vel_safe, cinématique mécanum
  /scan             360 rayons à 5 m, cadre `laser_link`, 10 Hz
  /imu/data_raw     centrale à plat, quaternion identité, 50 Hz

La tension, les angles de servo et les capacités restent à `capteurs_factices`, qui les
déclare déjà simulés : les dupliquer ici ferait deux provenances pour une même valeur.

Ce nœud ne remplace pas une qualification : il ne simule ni friction, ni patinage, ni
dynamique de roue. Il existe pour que le même trajet puisse être mesuré en `sim` et en
`hil` et que les deux chiffres se comparent.
"""
from __future__ import annotations

import math

import rclpy
from geometry_msgs.msg import TransformStamped, Twist
from nav_msgs.msg import Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import Imu, LaserScan
from rosgraph_msgs.msg import Clock
from tf2_ros import TransformBroadcaster

#: Rayons du LiDAR, et portée : le monde vide de la simulation ne rend rien d'autre.
NB_RAYONS = 360
PORTEE_M = 5.0


def integrer_pose(x: float, y: float, lacet: float,
                  vx: float, vy: float, wz: float, dt: float) -> tuple[float, float, float]:
    """Intègre une consigne mécanum pendant `dt` secondes, dans le repère du monde.

    Fonction pure : c'est elle qu'on teste, pas le nœud. Un robot mécanum se déplace dans
    les trois axes sans réorientation ; ignorer `vy` ferait d'un backend un chariot.
    """
    if not all(math.isfinite(v) for v in (x, y, lacet, vx, vy, wz, dt)) or dt <= 0.0:
        return x, y, lacet
    return (x + (vx * math.cos(lacet) - vy * math.sin(lacet)) * dt,
            y + (vx * math.sin(lacet) + vy * math.cos(lacet)) * dt,
            lacet + wz * dt)


class MaterielFactice(Node):
    """Backend de substitution : capteurs publiés, vitesses intégrées."""

    def __init__(self) -> None:
        super().__init__("materiel_factice")
        self.declare_parameter("periode_s", 0.02)
        self.declare_parameter("imu_vers_base", [1., 0., 0., 0., 1., 0., 0., 0., 1.])
        self.imu_vers_base = self.get_parameter("imu_vers_base").value
        periode = float(self.get_parameter("periode_s").value)

        self.pub_odom = self.create_publisher(Odometry, "/odom", 20)
        self.pub_scan = self.create_publisher(LaserScan, "/scan", 10)
        self.pub_imu = self.create_publisher(Imu, "/imu/data_raw", 50)
        self.pub_clock = self.create_publisher(Clock, "/clock", 10)
        self.pub_tf = TransformBroadcaster(self)

        self.create_subscription(Twist, "/cmd_vel_safe", self._sur_consigne, 20)
        self.consigne = (0.0, 0.0, 0.0)
        self.x = 0.0
        self.y = 0.0
        self.lacet = 0.0
        self.dernier = self.get_clock().now()

        if periode <= 0.0:
            raise ValueError("periode_s doit être strictement positive")
        self.create_timer(periode, self._cycle)
        self.create_timer(0.1, self._publier_scan)
        self.create_timer(0.02, self._publier_imu)
        self.create_timer(0.01, self._publier_horloge)
        self.get_logger().info(
            "matériel factice : /odom intégrée depuis /cmd_vel_safe, scan 360x5 m, horloge")

    def _sur_consigne(self, msg: Twist) -> None:
        """Garde la dernière consigne ; elle est intégrée au cycle suivant."""
        self.consigne = (msg.linear.x, msg.linear.y, msg.angular.z)

    def _cycle(self) -> None:
        """Intègre la consigne en cinématique mécanum et publie /odom."""
        maintenant = self.get_clock().now()
        dt = (maintenant - self.dernier).nanoseconds * 1e-9
        self.dernier = maintenant
        if not math.isfinite(dt) or dt <= 0.0:
            return
        vx, vy, wz = self.consigne
        self.x, self.y, self.lacet = integrer_pose(self.x, self.y, self.lacet,
                                                   vx, vy, wz, dt)

        odom = Odometry()
        odom.header.stamp = maintenant.to_msg()
        odom.header.frame_id = "odom"
        odom.child_frame_id = "base_link"
        odom.pose.pose.position.x = self.x
        odom.pose.pose.position.y = self.y
        odom.pose.pose.orientation.z = math.sin(self.lacet / 2.0)
        odom.pose.pose.orientation.w = math.cos(self.lacet / 2.0)
        odom.twist.twist.linear.x = vx
        odom.twist.twist.linear.y = vy
        odom.twist.twist.angular.z = wz
        self.pub_odom.publish(odom)

        tf = TransformStamped()
        tf.header = odom.header
        tf.child_frame_id = "base_link"
        tf.transform.translation.x = self.x
        tf.transform.translation.y = self.y
        tf.transform.rotation.z = odom.pose.pose.orientation.z
        tf.transform.rotation.w = odom.pose.pose.orientation.w
        self.pub_tf.sendTransform(tf)

    def _publier_scan(self) -> None:
        """Anneau complet à 5 m : le réflexe exige une couverture de 360°."""
        scan = LaserScan()
        scan.header.stamp = self.get_clock().now().to_msg()
        scan.header.frame_id = "laser_link"
        scan.angle_min = -math.pi
        scan.angle_max = math.pi
        scan.angle_increment = 2.0 * math.pi / NB_RAYONS
        scan.range_min = 0.05
        scan.range_max = PORTEE_M * 2.0
        scan.ranges = [PORTEE_M] * NB_RAYONS
        self.pub_scan.publish(scan)

    def _publier_imu(self) -> None:
        """Centrale à plat : orientation identité, aucune vitesse angulaire."""
        imu = Imu()
        imu.header.stamp = self.get_clock().now().to_msg()
        imu.header.frame_id = "imu_link"
        imu.orientation.w = 1.0
        # gravite exprimee dans le repere IMU (rotation inverse de base -> IMU).
        imu.linear_acceleration.x = 9.81 * self.imu_vers_base[6]
        imu.linear_acceleration.y = 9.81 * self.imu_vers_base[7]
        imu.linear_acceleration.z = 9.81 * self.imu_vers_base[8]
        self.pub_imu.publish(imu)

    def _publier_horloge(self) -> None:
        """Horloge du backend : sans elle, aucun nœud en `use_sim_time` ne fait un pas."""
        msg = Clock()
        msg.clock = self.get_clock().now().to_msg()
        self.pub_clock.publish(msg)


def main() -> None:
    """Point d'entrée du nœud."""
    rclpy.init()
    noeud = MaterielFactice()
    try:
        rclpy.spin(noeud)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
