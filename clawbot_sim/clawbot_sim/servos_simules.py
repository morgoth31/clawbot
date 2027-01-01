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
tient la place du MCU : il reçoit les mêmes angles en degrés et les applique aux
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
from std_msgs.msg import Int32MultiArray
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

try:
    from clawbot_arm_controller.servo_mapping import default_arm_specs, default_gripper_spec
except ImportError as exc:  # pragma: no cover - dépendance de paquet
    raise SystemExit(
        "clawbot_arm_controller est requis pour la correspondance servo -> articulation : "
        f"{exc}"
    )

# Durée du mouvement demandé aux contrôleurs. Assez longue pour que Gazebo ne saute pas,
# assez courte pour que la latence du chemin reste négligeable devant celle du servo réel.
DUREE_MOUVEMENT_S = 0.35


class ServosSimules(Node):
    """Applique `/arm/servo_cmd_safe` aux contrôleurs Gazebo, comme le MCU réel."""

    def __init__(self) -> None:
        super().__init__("servos_simules")
        self.declare_parameter("sujet_consigne", "/arm/servo_cmd_safe")
        self.declare_parameter("controleur_bras", "/bras_controller/joint_trajectory")
        self.declare_parameter("controleur_pince", "/pince_controller/joint_trajectory")

        self.specs = {s.servo_id: s for s in default_arm_specs()}
        self.specs[default_gripper_spec().servo_id] = default_gripper_spec()

        self.pub_bras = self.create_publisher(
            JointTrajectory, self.get_parameter("controleur_bras").value, 10)
        self.pub_pince = self.create_publisher(
            JointTrajectory, self.get_parameter("controleur_pince").value, 10)
        self.create_subscription(
            Int32MultiArray, self.get_parameter("sujet_consigne").value, self._sur_consigne, 10)

        # Dernière position appliquée par articulation, pour n'envoyer que ce qui change.
        self._derniere = {}
        self.get_logger().info(
            "servos simulés prêts : %d servos, consigne %s"
            % (len(self.specs), self.get_parameter("sujet_consigne").value))

    def _sur_consigne(self, msg: Int32MultiArray) -> None:
        """Une consigne reçue = angles en degrés, par identifiant de servo.

        Un identifiant inconnu est ignoré avec un avertissement : mieux vaut ne pas bouger
        que d'appliquer un angle au mauvais axe. Une valeur hors plage est bornée par
        `to_joint_rad`, exactement comme le fait le MCU.
        """
        bras, pince = {}, {}
        for index, valeur in enumerate(msg.data):
            spec = self.specs.get(index + 1)
            if spec is None:
                self.get_logger().warning("servo inconnu : %d" % (index + 1))
                continue
            q = spec.to_joint_rad(float(valeur))
            if abs(q - self._derniere.get(spec.joint, 1e9)) < 1e-4:
                continue
            self._derniere[spec.joint] = q
            if spec.servo_id == 6:
                pince[spec.joint] = q
            else:
                bras[spec.joint] = q
        self._envoie(self.pub_bras, bras)
        self._envoie(self.pub_pince, pince)

    def _envoie(self, editeur, positions: dict) -> None:
        if not positions:
            return
        traj = JointTrajectory()
        traj.joint_names = list(positions)
        point = JointTrajectoryPoint()
        point.positions = [positions[nom] for nom in traj.joint_names]
        point.time_from_start.sec = int(DUREE_MOUVEMENT_S)
        point.time_from_start.nanosec = int((DUREE_MOUVEMENT_S % 1.0) * 1e9)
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
