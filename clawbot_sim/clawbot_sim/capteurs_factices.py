#!/usr/bin/env python3
"""Capteurs que Gazebo ne fournit pas — et qui sont donc SIMULÉS, pas mesurés.

Le modèle Gazebo donne le LiDAR, l'IMU, l'odométrie et les roues. Il ne donne pas :

  /voltage                 la batterie n'existe pas dans la simulation
  /arm/servo_angles        le bras n'est pas dans le modèle physique (étape 5)
  /clawbot/capabilities/state  ni la carte de capacité ni le bus de servos

Ces trois flux sont publiés ici avec une valeur fixe et une provenance explicite. Rien
ne doit laisser croire qu'un angle de servo vient d'une mesure : le mode SIL est annoncé
sur `/sim/provenance` et dans le journal, et une articulation inconnue n'est jamais
présentée comme une position réelle.

Valeurs :
  tension   11,8 V   — pack 3S nominal, au-dessus du seuil de coupure de S1
  bras      [90, 180, 0, 0, 90, 149] — pose de repos validée par l'opérateur le 2026-11-11,
            celle qu'exige `config/preconditions.yaml` pour un skill qui déplace la base
  capacités base et lidar ACTIVE (ils existent vraiment dans Gazebo) ;
            arm, navigation, mapping, detection INACTIVE (absents du modèle)
"""
from __future__ import annotations

import json

import rclpy
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.node import Node
from tf2_ros import TransformBroadcaster
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Float32, Int32MultiArray, String

POSE_REPOS = [90, 180, 0, 0, 90, 149]
TENSION_V = 11.8
CAPACITES = [
    {"name": "base", "state": "ACTIVE", "source": "gazebo"},
    {"name": "lidar", "state": "ACTIVE", "source": "gazebo"},
    {"name": "arm", "state": "INACTIVE", "source": "absent du modele Gazebo"},
    {"name": "navigation", "state": "INACTIVE", "source": "nav2 non lancee en SIL"},
    {"name": "mapping", "state": "INACTIVE", "source": "slam non lance en SIL"},
    {"name": "detection", "state": "INACTIVE", "source": "camera non branchee en SIL"},
]


class CapteursFactices(Node):
    """Publie les trois flux manquants, à 10 Hz, avec leur provenance."""

    def __init__(self) -> None:
        super().__init__("capteurs_factices_sil")
        d = "valeur simulee, pas une mesure"
        self.declare_parameter("tension_v", TENSION_V, ParameterDescriptor(description=d))
        self.declare_parameter("periode_s", 0.1,
                               ParameterDescriptor(description="periode de publication"))
        tension = float(self.get_parameter("tension_v").value)
        periode = float(self.get_parameter("periode_s").value)

        self.pub_tension = self.create_publisher(Float32, "/voltage", 10)
        self.pub_angles = self.create_publisher(Int32MultiArray, "/arm/servo_angles", 10)
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub_capa = self.create_publisher(String, "/clawbot/capabilities/state", qos)
        self.pub_prov = self.create_publisher(String, "/sim/provenance", qos)
        # Gazebo publie une odométrie mais pas le repère TF correspondant : sans lui, RViz
        # n'a pas de `odom -> base_footprint` et le robot flotte à l'origine de la carte.
        self._tf = TransformBroadcaster(self)
        self.create_subscription(Odometry, "/odom", self._sur_odom, 20)

        self._doc_capa = json.dumps({"capabilities": CAPACITES, "provenance": "simule"})
        self.pub_capa.publish(String(data=self._doc_capa))
        self.pub_prov.publish(String(data=json.dumps({
            "mode": "SIL",
            "reel": ["/scan", "/imu/data_raw", "/odom", "/joint_states", "/clock"],
            "simule": ["/voltage", "/arm/servo_angles", "/clawbot/capabilities/state"],
            "note": "le bras n'est pas dans le modele physique : ses angles sont une pose "
                    "de repos fixe, jamais une mesure",
        }, ensure_ascii=False)))
        self.get_logger().info("capteurs simulés : tension %.1f V, bras %s (pose de repos)"
                               % (tension, POSE_REPOS))
        self._tension = tension
        self.create_timer(periode, self._publier)

    def _sur_odom(self, msg: Odometry) -> None:
        t = TransformStamped()
        t.header.stamp = msg.header.stamp
        t.header.frame_id = msg.header.frame_id or "odom"
        t.child_frame_id = msg.child_frame_id or "base_footprint"
        t.transform.translation.x = msg.pose.pose.position.x
        t.transform.translation.y = msg.pose.pose.position.y
        t.transform.translation.z = msg.pose.pose.position.z
        t.transform.rotation = msg.pose.pose.orientation
        self._tf.sendTransform(t)

    def _publier(self) -> None:
        self.pub_tension.publish(Float32(data=self._tension))
        angle = Int32MultiArray()
        angle.data = list(POSE_REPOS)
        self.pub_angles.publish(angle)
        self.pub_capa.publish(String(data=self._doc_capa))


def main() -> None:
    rclpy.init()
    noeud = CapteursFactices()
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
