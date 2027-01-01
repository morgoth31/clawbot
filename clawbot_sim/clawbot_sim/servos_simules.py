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

# Durée du mouvement : plancher pour un flux de petites consignes, et vitesse maximale pour un
# grand saut (manette, but à un seul point). Un saut de pince en 0,35 s dépassait la tolérance
# de suivi du contrôleur, qui se figeait (« Holding position due to state tolerance violation »).
DUREE_MOUVEMENT_S = 0.35
VITESSE_RAD_S = {"bras": 2.0, "pince": 0.5}


def duree_s(groupe, noms, positions, mesure) -> float:
    ecart = max(abs(q - mesure.get(n, q)) for n, q in zip(noms, positions))
    return max(DUREE_MOUVEMENT_S, ecart / VITESSE_RAD_S[groupe])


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
        self.cible = {}
        self.mesure = {}

    def amorcer(self, noms, positions) -> None:
        """Positions mesurées : elles n'écrasent jamais une consigne déjà reçue."""
        for nom, q in zip(noms, positions):
            if nom in self.axes_bras or nom == self.axe_pince:
                self.mesure[nom] = float(q)
                self.cible.setdefault(nom, float(q))

    def consigne(self, donnees):
        """Rend (« bras » | « pince », noms, positions). Lève ValueError si inapplicable."""
        if len(donnees) != 2:
            raise ValueError(f"attendu [servo, angle], recu {len(donnees)} valeurs")
        spec = self.specs.get(int(donnees[0]))
        if spec is None:
            raise ValueError(f"servo inconnu : {donnees[0]}")
        angle = min(spec.max_deg, max(spec.min_deg, float(donnees[1])))
        est_pince = spec.joint == self.axe_pince
        noms = [self.axe_pince] if est_pince else self.axes_bras
        manquants = [n for n in noms if n not in self.cible and n != spec.joint]
        if manquants:
            raise ValueError(f"position mesuree inconnue : {manquants}")
        self.cible[spec.joint] = spec.to_joint_rad(angle)
        return ("pince" if est_pince else "bras"), list(noms), [self.cible[n] for n in noms]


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
        self.create_subscription(
            JointState, "/joint_states",
            lambda m: self.cible.amorcer(m.name, m.position), 10)
        self.create_subscription(
            Int32MultiArray, self.get_parameter("sujet_consigne").value, self._sur_consigne, 50)
        self.get_logger().info("servos simulés prêts : 6 servos, consigne [servo, angle]")

    def _sur_consigne(self, msg: Int32MultiArray) -> None:
        try:
            groupe, noms, positions = self.cible.consigne(list(msg.data))
        except ValueError as exc:
            self.get_logger().error(f"consigne ignorée : {exc}")
            return
        traj = JointTrajectory()
        traj.joint_names = noms
        point = JointTrajectoryPoint()
        point.positions = positions
        duree = duree_s(groupe, noms, positions, self.cible.mesure)
        point.time_from_start.sec = int(duree)
        point.time_from_start.nanosec = int((duree % 1.0) * 1e9)
        traj.points = [point]
        self.editeurs[groupe].publish(traj)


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
