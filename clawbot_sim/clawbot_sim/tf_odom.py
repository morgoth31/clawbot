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
"""Publie `odom -> base_link` à partir de `/odom`.

Le modèle Gazebo publie l'odométrie sur `/odom`, et `robot_state_publisher` publie
`base_link -> laser_link` depuis les positions articulaires. Personne, en revanche, ne
reliait `odom` à `base_link` : l'arbre TF était coupé en deux. Les scénarios de déplacement
ne s'en apercevaient pas — ils lisent `/odom` — mais Nav2 et SLAM Toolbox refusent de
travailler sans cette transformation, et le refus ressemble à une erreur de navigation.

Sur le robot, c'est le pilote de base qui publie cette transformation ; ici, c'est ce nœud,
et il ne fait que cela.
"""
from __future__ import annotations

import rclpy
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from tf2_ros import TransformBroadcaster


class TfOdom(Node):
    """Recopie la pose d'`/odom` en transformation `odom -> base_link`."""

    def __init__(self) -> None:
        super().__init__("tf_odom")
        self.pub = TransformBroadcaster(self)
        self.create_subscription(Odometry, "/odom", self._sur_odom, qos_profile_sensor_data)

    def _sur_odom(self, msg: Odometry) -> None:
        """Une pose reçue vaut une transformation publiée, à l'identique."""
        tf = TransformStamped()
        tf.header.stamp = msg.header.stamp
        tf.header.frame_id = msg.header.frame_id or "odom"
        tf.child_frame_id = msg.child_frame_id or "base_link"
        tf.transform.translation.x = msg.pose.pose.position.x
        tf.transform.translation.y = msg.pose.pose.position.y
        tf.transform.translation.z = msg.pose.pose.position.z
        tf.transform.rotation = msg.pose.pose.orientation
        self.pub.sendTransform(tf)


def main() -> None:
    """Point d'entrée du nœud."""
    rclpy.init()
    noeud = TfOdom()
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
