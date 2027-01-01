"""Recopie les cinq doigts asservis de la pince depuis `grip_joint`.

Pourquoi ce nœud existe : la description commune porte des articulations `<mimic>` pour les
cinq doigts de la pince (rlink_joint2/3, llink_joint1/2/3). Ni `robot_state_publisher`, ni
`gz_ros2_control`, ni la conversion URDF -> SDF ne les honorent : SDFormat n'a pas de
mécanisme d'asservissement, et la conversion supprime l'élément. Résultat mesuré avant ce
nœud : le doigt moteur tournait, les cinq autres restaient à zéro.

**Ce que le nœud suit : la CONSIGNE, pas la mesure.** Une première version lisait
`grip_joint` dans `/joint_states` ; mesuré, la pince devenait alors incapable d'atteindre une
position — `error_code: -4`, « Aborted due to path tolerance violation » sur toute consigne —
parce que les doigts, commandés d'après la position *atteinte* du doigt moteur, freinaient ce
doigt avec un temps de retard : une boucle fermée sur sa propre mesure. Le nœud suit
maintenant la référence du contrôleur de trajectoire (`/pince_controller/controller_state`, champ
`reference`), donc les six doigts avancent ensemble. La mesure reste la seule source de
vérité pour vérifier ensuite que le doigt moteur est bien arrivé.

Les multiplicateurs sont lus dans la description publiée (`/robot_description`) au lieu de
recopier une table : c'est le seul moyen que la valeur utilisée ne puisse pas diverger de la
description. Le nœud publie la consigne de groupe attendue par `doigts_controller` à chaque
changement de référence.
"""
from __future__ import annotations

import threading
import xml.etree.ElementTree as ET

import rclpy
from control_msgs.msg import JointTrajectoryControllerState
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Float64MultiArray, String

CONTROLEUR_DOIGTS = "/doigts_controller/commands"
# `~/state` est obsolète et ne remplit que `desired`/`actual` : `reference` y est toujours vide,
# le rappel sortait donc en silence et les cinq doigts ne bougeaient jamais.
ETAT_PINCE = "/pince_controller/controller_state"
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
        # La CONSIGNE, pas la mesure : voir l'en-tête du module. Suivre /joint_states
        # faisait freiner le doigt moteur par ses propres doigts, avec un temps de retard
        # (mesuré : « Aborted due to path tolerance violation » sur toute consigne).
        self.create_subscription(JointTrajectoryControllerState, ETAT_PINCE,
                                 self._sur_etat_pince, 10)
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

    def _sur_etat_pince(self, message: JointTrajectoryControllerState) -> None:
        # `reference` est vide tant qu'aucune trajectoire n'est active, alors que
        # `joint_names` est toujours rempli : indexer sans vérifier la longueur faisait
        # planter le nœud au premier message (IndexError), les doigts restaient figés et le
        # doigt moteur se bloquait contre eux.
        if MOTIF_GRIP not in message.joint_names:
            return
        if len(message.reference.positions) != len(message.joint_names):
            return
        valeur = message.reference.positions[message.joint_names.index(MOTIF_GRIP)]
        if self._derniere is not None and abs(valeur - self._derniere) < self._tolerance:
            return
        with self._verrou:
            table = dict(self._table)
        if not table:
            return              # description pas encore reçue : la valeur sera reprise ensuite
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
