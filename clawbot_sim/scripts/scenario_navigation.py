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
"""Scénario de navigation : un mètre en avant, retour au départ, carte enregistrée.

Le critère de l'étape 3 est un chiffre : la distance entre la pose de départ et la pose
d'arrivée, mesurée sur `/odom` par ce processus, qui ne fait que lire. « Le goal a réussi »
n'est pas une preuve de retour au départ ; un goal peut réussir à 40 cm de la cible dans la
tolérance du planificateur.

La carte est enregistrée par le service de SLAM Toolbox : une navigation qui marche sans
carte enregistrée ne laisse rien à réutiliser.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import rclpy
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from slam_toolbox.srv import SaveMap
from std_msgs.msg import String


class ScenarioNavigation(Node):
    """Envoie deux goals et mesure ce qui a réellement été parcouru."""

    def __init__(self) -> None:
        super().__init__("scenario_navigation")
        self.x = 0.0
        self.y = 0.0
        self.lacet = 0.0
        self.recu = 0
        self.create_subscription(Odometry, "/odom", self._sur_odom, 20)
        # Qui a réellement piloté la base ? Nav2 doit passer par le réflexe (source
        # « nav2 »), jamais publier sur /cmd_vel_safe. Sans cette trace, « ça a bougé » ne
        # prouve pas que la chaîne de sûreté était dans le circuit.
        self.sources: dict[str, int] = {}
        self.create_subscription(String, "/s1/reflex/decision", self._sur_decision, 20)
        self.client = ActionClient(self, NavigateToPose, "/navigate_to_pose")
        self.sauvegarde = self.create_client(SaveMap, "/slam_toolbox/save_map")

    def _sur_decision(self, msg: String) -> None:
        """Compte les décisions du réflexe par source de consigne."""
        try:
            source = json.loads(msg.data).get("source", "?")
        except ValueError:
            return
        self.sources[source] = self.sources.get(source, 0) + 1

    def _sur_odom(self, msg: Odometry) -> None:
        p = msg.pose.pose
        self.x, self.y = p.position.x, p.position.y
        q = p.orientation
        self.lacet = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.recu += 1

    def _attendre(self, condition, limite_s: float, periode: float = 0.1) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=periode)
            if condition():
                return True
        return False

    def _goal(self, x: float, y: float, limite_s: float) -> tuple[bool, str]:
        """Envoie un goal dans le repère `map` et attend son issue."""
        but = NavigateToPose.Goal()
        but.pose = PoseStamped()
        but.pose.header.frame_id = "map"
        but.pose.header.stamp = self.get_clock().now().to_msg()
        but.pose.pose.position.x = x
        but.pose.pose.position.y = y
        but.pose.pose.orientation.w = 1.0
        envoi = self.client.send_goal_async(but)
        if not self._attendre(lambda: envoi.done(), 10.0):
            return False, "envoi du goal non abouti"
        handle = envoi.result()
        if not handle.accepted:
            return False, "goal refusé"
        resultat = handle.get_result_async()
        if not self._attendre(lambda: resultat.done(), limite_s):
            return False, f"goal non terminé en {limite_s:.0f} s"
        issue = resultat.result()
        return issue.status == 4, f"statut {issue.status}"


def main() -> int:
    """Point d'entrée : deux goals, une mesure, une carte."""
    nom_carte = sys.argv[1] if len(sys.argv) > 1 else "clawbot_piece"
    distance = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    rclpy.init()
    noeud = ScenarioNavigation()
    code = 1
    try:
        if not noeud._attendre(lambda: noeud.recu > 5, 60.0):
            print("aucune odométrie : la base ne publie pas", file=sys.stderr)
            return 1
        if not noeud.client.wait_for_server(timeout_sec=60.0):
            print("serveur /navigate_to_pose absent", file=sys.stderr)
            return 1
        depart = (noeud.x, noeud.y, noeud.lacet)
        print(f"départ : x={depart[0]:+.4f} y={depart[1]:+.4f} lacet={depart[2]:+.4f}")

        ok_aller, motif_aller = noeud._goal(depart[0] + distance, depart[1], 120.0)
        print(f"aller  : {'réussi' if ok_aller else 'échec'} ({motif_aller})")
        pose_aller = (noeud.x, noeud.y)

        ok_retour, motif_retour = noeud._goal(depart[0], depart[1], 120.0)
        print(f"retour : {'réussi' if ok_retour else 'échec'} ({motif_retour})")

        ecart = math.hypot(noeud.x - depart[0], noeud.y - depart[1])
        avance = math.hypot(pose_aller[0] - depart[0], pose_aller[1] - depart[1])
        print(f"avance mesurée à l'aller : {avance:.4f} m (cible {distance:.2f})")
        print(f"écart au départ après retour : {ecart:.4f} m")
        # Un robot immobile satisfait « retour au départ » : le critère ne veut rien dire si
        # l'aller n'a pas eu lieu. On exige l'aller réussi AVANT de juger le retour.
        if not ok_aller or avance < 0.8 * distance:
            verdict = "ECHEC"
            print(f"verdict : ECHEC (aller non réalisé : {avance:.4f} m sur {distance:.2f})")
        elif not ok_retour:
            verdict = "ECHEC"
            print("verdict : ECHEC (retour refusé ou non terminé)")
        else:
            verdict = "OK" if ecart <= 0.20 else "ECART"
            print(f"verdict : {verdict} (critère 0,20 m)")
        print(f"sources vues par le réflexe : {noeud.sources}")
        if not noeud.sources.get("nav2"):
            verdict = "ECHEC"
            print("verdict : ECHEC — aucune consigne de source « nav2 » n'a été vue : "
                  "Nav2 n'est pas passé par le réflexe")

        # La carte : sans elle, la navigation ne laisse rien à réutiliser.
        if noeud.sauvegarde.wait_for_service(timeout_sec=10.0):
            requete = SaveMap.Request()
            # `name` est un std_msgs/String, pas une chaîne : l'affecter directement lève
            # une AssertionError au premier appel.
            # Chemin absolu : le service écrit dans le répertoire courant du nœud, qui est
            # celui du conteneur. Un nom relatif rend une carte annoncée « enregistrée » et
            # introuvable sur l'hôte.
            requete.name.data = (nom_carte if os.path.isabs(nom_carte)
                                 else os.path.join(os.getcwd(), nom_carte))
            futur = noeud.sauvegarde.call_async(requete)
            if noeud._attendre(lambda: futur.done(), 20.0):
                print(f"carte enregistrée : {nom_carte}.pgm / .yaml")
            else:
                print("carte non enregistrée : service muet", file=sys.stderr)
        else:
            print("service de sauvegarde absent", file=sys.stderr)

        print(json.dumps({"depart": depart, "ecart_m": round(ecart, 4),
                          "avance_m": round(avance, 4),
                          "aller": ok_aller, "retour": ok_retour}))
        code = 0 if verdict == "OK" else 2
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return code


if __name__ == "__main__":
    sys.exit(main())
