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
"""Servos simulés : le remplaçant en simulation du bus série du bras.

Sur le robot, la chaîne est `arm_guard -> /arm/servo_cmd_safe -> MCU -> servos`. Ici, ce nœud
tient la place du MCU : il reçoit les mêmes messages `[servo, degrés]` et les applique aux
contrôleurs Gazebo. Un nœud de simulation qui recevrait directement les consignes du
planificateur ne prouverait rien du chemin réel — ni le garde, ni la réservation, ni le
`safety/hold`.

La conversion degrés -> radians passe par `clawbot_arm_controller.servo_mapping`, la même
source que `arm_trajectory_server`. Aucun facteur, aucun zéro n'est recopié ici : si le zéro
d'un servo change dans `servo_mapping`, la simulation change avec lui.

Les angles mesurés ne sont **pas** publiés ici : `capteurs_factices` les lit dans les
positions articulaires réellement simulées et publie `/arm/servo_angles`. Deux éditeurs sur
le même sujet mesureraient deux choses différentes.
"""
from __future__ import annotations

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import Int32MultiArray
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

try:
    from clawbot_arm_controller.servo_mapping import default_arm_specs, default_gripper_spec
except ImportError as exc:  # pragma: no cover - dépendance de paquet
    raise SystemExit(
        "clawbot_arm_controller est requis pour la correspondance servo -> articulation : "
        f"{exc}"
    )

# Un servo va vers sa consigne à vitesse limitée ; il ne saute pas et ne repart pas de zéro à
# chaque message. Une première version relançait une trajectoire de 0,35 s à chaque consigne : le
# contrôleur repartait de la position mesurée 50 fois par seconde, le bras restait sur place puis
# rattrapait d'un coup, et se figeait parfois (« state tolerance violation »).
PERIODE_S = 0.05
# Bras : la limite du modèle est 1 rad/s. Pince : le retard de suivi vaut vitesse / 10 ; à 0,5
# rad/s il atteignait la tolérance du contrôleur (0,05 rad) et la pince se figeait.
VITESSE_RAD_S = {"bras": 0.9, "pince": 0.3}
# Un servo bloqué par un objet continue de pousser. Ici la consigne reste à cette distance de la
# position mesurée : sous la tolérance du contrôleur (0,05 rad), qui sinon se fige au premier
# contact. Figée, la pince restait à 95° même quand la balle n'était plus là.
AVANCE_PINCE_RAD = 0.04


class CibleServos:
    """Cible articulaire complète, mise à jour servo par servo (logique pure).

    Le message est celui du robot : `[numero_du_servo, angle_deg]`, un servo par message (voir
    `base_driver.Servocallback`). Ce n'est PAS une liste de six angles. Les contrôleurs Gazebo
    refusent une trajectoire partielle (`allow_partial_joints_goal: false`) : il faut donc leur
    donner tous les axes, ceux qui ne sont pas commandés gardant leur position MESURÉE au
    départ.
    """

    def __init__(self, specs_bras, spec_pince) -> None:
        self.specs = {s.servo_id: s for s in [*specs_bras, spec_pince]}
        self.axes_bras = [s.joint for s in specs_bras]
        self.axe_pince = spec_pince.joint
        self.cible = {}        # dernière consigne reçue
        self.commande = {}     # position envoyée, qui rejoint la cible à vitesse limitée
        self.mesure = {}       # position réelle de la pince, si elle est suivie

    def amorcer(self, noms, positions) -> None:
        """Positions mesurées : elles n'écrasent jamais une consigne déjà reçue."""
        for nom, q in zip(noms, positions):
            if nom in self.axes_bras or nom == self.axe_pince:
                self.cible.setdefault(nom, float(q))
                self.commande.setdefault(nom, float(q))

    def mesurer(self, noms, positions) -> None:
        """Position réelle de la pince : c'est elle qui dit si un objet la retient."""
        for nom, q in zip(noms, positions):
            if nom == self.axe_pince:
                self.mesure[nom] = float(q)

    def consigne(self, donnees):
        """Enregistre la consigne. Lève ValueError si elle est inapplicable."""
        if len(donnees) != 2:
            raise ValueError(f"attendu [servo, angle], recu {len(donnees)} valeurs")
        spec = self.specs.get(int(donnees[0]))
        if spec is None:
            raise ValueError(f"servo inconnu : {donnees[0]}")
        groupe = self.groupe(spec.joint)
        manquants = [n for n in self.axes(groupe) if n not in self.commande]
        if manquants:
            raise ValueError(f"position mesuree inconnue : {manquants}")
        angle = min(spec.max_deg, max(spec.min_deg, float(donnees[1])))
        self.cible[spec.joint] = spec.to_joint_rad(angle)

    def groupe(self, joint: str) -> str:
        return "pince" if joint == self.axe_pince else "bras"

    def axes(self, groupe: str) -> list:
        return [self.axe_pince] if groupe == "pince" else list(self.axes_bras)

    def avancer(self, groupe: str, dt: float):
        """Rapproche la commande de la cible. Rend (noms, positions), ou None si rien ne bouge."""
        noms, pas = self.axes(groupe), VITESSE_RAD_S[groupe] * dt
        if any(n not in self.commande for n in noms):
            return None
        bouge = False
        for n in noms:
            ecart = self.cible[n] - self.commande[n]
            if abs(ecart) > 1e-6:
                self.commande[n] += max(-pas, min(pas, ecart))
                bouge = True
            if n in self.mesure:
                retenu = self.mesure[n]
                self.commande[n] = max(retenu - AVANCE_PINCE_RAD,
                                       min(retenu + AVANCE_PINCE_RAD, self.commande[n]))
        return (noms, [self.commande[n] for n in noms]) if bouge else None


class ServosSimules(Node):
    """Applique `/arm/servo_cmd_safe` aux contrôleurs Gazebo, comme le MCU réel."""

    def __init__(self, **kwargs) -> None:
        super().__init__("servos_simules", **kwargs)
        self.declare_parameter("sujet_consigne", "/arm/servo_cmd_safe")
        self.declare_parameter("controleur_bras", "/bras_controller/joint_trajectory")
        self.declare_parameter("controleur_pince", "/pince_controller/joint_trajectory")
        self.cible = CibleServos(default_arm_specs(), default_gripper_spec())
        self.editeurs = {
            nom: self.create_publisher(
                JointTrajectory, self.get_parameter(f"controleur_{nom}").value, 10)
            for nom in ("bras", "pince")}
        self.create_subscription(JointState, "/joint_states", self._sur_etat, 10)
        self.create_subscription(
            Int32MultiArray, self.get_parameter("sujet_consigne").value, self._sur_consigne, 50)
        # Horloge du nœud : temps simulé si use_sim_time, la vitesse reste juste si Gazebo ralentit.
        self.create_timer(PERIODE_S, self._tick)
        self.get_logger().info("servos simulés prêts : 6 servos, consigne [servo, angle]")

    def _sur_etat(self, msg: JointState) -> None:
        self.cible.amorcer(msg.name, msg.position)
        self.cible.mesurer(msg.name, msg.position)

    def _sur_consigne(self, msg: Int32MultiArray) -> None:
        try:
            self.cible.consigne(list(msg.data))
        except ValueError as exc:
            self.get_logger().error(f"consigne ignorée : {exc}")

    def _tick(self) -> None:
        for groupe, editeur in self.editeurs.items():
            pas = self.cible.avancer(groupe, PERIODE_S)
            if pas is None:
                continue
            traj = JointTrajectory()
            traj.joint_names, positions = pas
            point = JointTrajectoryPoint(positions=positions)
            point.time_from_start.nanosec = int(PERIODE_S * 1e9)
            traj.points = [point]
            editeur.publish(traj)


def main() -> None:
    rclpy.init()
    noeud = ServosSimules()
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
