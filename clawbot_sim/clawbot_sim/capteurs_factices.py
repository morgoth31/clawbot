#!/usr/bin/env python3
"""Substituts de capteurs réservés aux modes SIM et TEST."""
from __future__ import annotations

import json

import rclpy
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32, Int32MultiArray, String

from .etat_bras_sim import angles_depuis_joints, charger_specs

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
    """Batterie et capacités factices ; bras lu dans Gazebo en mode sim."""

    def __init__(self) -> None:
        super().__init__("capteurs_factices_sil")
        self.declare_parameter("mode", "sim")
        self.declare_parameter("mapping_bras", "")
        self._mode = str(self.get_parameter("mode").value)
        if self._mode not in ("sim", "test"):
            raise ValueError("capteurs_factices : mode sim ou test uniquement")
        self._specs = None
        if self._mode == "sim":
            self._specs = charger_specs(str(self.get_parameter("mapping_bras").value))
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
        # TF d'odométrie appartient à tf_odom (SIM) ou materiel_factice (TEST).
        # Ne jamais le republier ici.
        self._doc_capa = json.dumps({"capabilities": CAPACITES, "provenance": "simule"})
        self.pub_capa.publish(String(data=self._doc_capa))
        if self._mode == "sim":
            self.create_subscription(JointState, "/joint_states", self._sur_joints,
                                     qos_profile_sensor_data)
        self.pub_prov.publish(String(data=json.dumps({
            "mode": self._mode,
            "physique": False,
            "servo_angles": ("positions articulaires Gazebo converties en degrés"
                             if self._mode == "sim" else "pose fixe du backend de test"),
            "tension": "factice",
            "capacites": "factice (migration vers gestionnaire réel restante)",
        }, ensure_ascii=False)))
        self.get_logger().info("capteurs simulés : mode %s, tension %.1f V"
                               % (self._mode, tension))
        self._tension = tension
        self.create_timer(periode, self._publier)

    def _sur_joints(self, msg: JointState) -> None:
        # Pas de répétition par le timer : le silence de Gazebo doit rester un silence
        # pour les consommateurs qui surveillent l'âge des angles.
        valeurs = angles_depuis_joints(msg.name, msg.position, self._specs)
        self.pub_angles.publish(Int32MultiArray(data=valeurs))

    def _publier(self) -> None:
        self.pub_tension.publish(Float32(data=self._tension))
        if self._mode == "test":
            self.pub_angles.publish(Int32MultiArray(data=list(POSE_REPOS)))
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
