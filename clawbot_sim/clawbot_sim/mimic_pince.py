"""Recopie les cinq doigts asservis de la pince depuis `grip_joint`.

Pourquoi ce nœud existe : la description commune porte des articulations `<mimic>` pour les
cinq doigts de la pince (rlink_joint2/3, llink_joint1/2/3). Ni `robot_state_publisher`, ni
`gz_ros2_control`, ni la conversion URDF -> SDF ne les honorent : SDFormat n'a pas de
mécanisme d'asservissement, et la conversion supprime l'élément. Résultat mesuré avant ce
nœud : le doigt moteur tournait, les cinq autres restaient à zéro.

Le nœud lit les multiplicateurs **dans la description publiée** (`/robot_description`) au
lieu de recopier une table : c'est le seul moyen que la valeur affichée ne puisse pas
diverger de la description. Il publie ensuite la consigne de groupe attendue par
`doigts_controller` (JointGroupForwardCommandController) à chaque changement de `grip_joint`.
"""
from __future__ import annotations

import threading
import xml.etree.ElementTree as ET

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64MultiArray, String

CONTROLEUR_DOIGTS = "/doigts_controller/commands"
MOTIF_GRIP = "grip_joint"


def multiplicateurs(description: str, moteur: str = MOTIF_GRIP) -> dict[str, float]:
    """{joint asservi: multiplicateur} lus dans une description URDF."""
    racine = ET.fromstring(description)
    table = {}
    for joint in racine.findall("joint"):
        mimic = joint.find("mimic")
        if mimic is None:
            continue
        if mimic.get("joint") != moteur:
            continue
        nom = joint.get("name")
        if not nom:
            continue
        table[nom] = float(mimic.get("multiplier", "1"))
    return table


def positions_doigts(valeur_moteur: float, table: dict[str, float],
                     ordre: list[str]) -> list[float]:
    """Consigne de chaque doigt pour une position donnée du doigt moteur.

    `ordre` est l'ordre déclaré par le contrôleur : le message est un vecteur, la position
    dans le vecteur doit correspondre au joint, pas à l'ordre d'itération d'un dictionnaire.
    """
    manquants = [nom for nom in ordre if nom not in table]
    if manquants:
        raise KeyError(f"joints asservis absents de la description : {manquants}")
    return [table[nom] * valeur_moteur for nom in ordre]


class RecopiePince(Node):
    """Publie la consigne des doigts à chaque changement du doigt moteur."""

    def __init__(self) -> None:
        super().__init__("mimic_pince")
        self.declare_parameter("ordre", ["rlink_joint2", "rlink_joint3",
                                         "llink_joint1", "llink_joint2", "llink_joint3"])
        self.declare_parameter("tolerance", 1e-4)
        self._ordre = [str(v) for v in self.get_parameter("ordre").value]
        self._tolerance = float(self.get_parameter("tolerance").value)
        self._table: dict[str, float] = {}
        self._verrou = threading.Lock()
        self._derniere: float | None = None

        qos_description = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                                      reliability=ReliabilityPolicy.RELIABLE,
                                      history=HistoryPolicy.KEEP_LAST)
        self.create_subscription(String, "/robot_description", self._sur_description,
                                 qos_description)
        self.create_subscription(JointState, "/joint_states", self._sur_etats, 10)
        self._publication = self.create_publisher(Float64MultiArray, CONTROLEUR_DOIGTS, 10)
        self.get_logger().info(
            f"mimic_pince : recopie {MOTIF_GRIP} vers {', '.join(self._ordre)} ; "
            "en attente de /robot_description")

    def _sur_description(self, message: String) -> None:
        try:
            table = multiplicateurs(message.data)
        except ET.ParseError as erreur:
            self.get_logger().error(f"description illisible : {erreur}")
            return
        if not table:
            self.get_logger().error(
                "aucune articulation asservie dans /robot_description : la pince ne se "
                "fermera pas. La description publiée est-elle bien celle du XACRO commun ?")
            return
        with self._verrou:
            self._table = table
        self.get_logger().info(
            "pince : " + ", ".join(f"{n} x{m:+g}" for n, m in sorted(table.items())))

    def _sur_etats(self, message: JointState) -> None:
        with self._verrou:
            table = dict(self._table)
        if not table or MOTIF_GRIP not in message.name:
            return
        valeur = message.position[message.name.index(MOTIF_GRIP)]
        if self._derniere is not None and abs(valeur - self._derniere) < self._tolerance:
            return
        self._derniere = valeur
        try:
            positions = positions_doigts(valeur, table, self._ordre)
        except KeyError as erreur:
            self.get_logger().error(str(erreur))
            return
        self._publication.publish(Float64MultiArray(data=positions))


def main(argv: list[str] | None = None) -> int:
    rclpy.init(args=argv)
    noeud = RecopiePince()
    try:
        rclpy.spin(noeud)
    except KeyboardInterrupt:
        pass
    finally:
        noeud.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
