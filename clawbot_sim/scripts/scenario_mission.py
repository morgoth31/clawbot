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
"""Mission « trouve la balle rouge et reviens au départ ».

Trois choses sont mesurées, et séparément, parce qu'elles peuvent échouer indépendamment :

1. la perception — l'écart entre la position de la balle vue par le robot et sa position
   réelle dans Gazebo, lue sur `/world/.../pose/info`, jamais par le même chemin ;
2. la navigation — un goal de Nav2 à la distance d'arrêt calculée pour le bras (voir
   `clawbot_sim.approche`), qui passe par le réflexe ;
3. le retour — la distance entre la pose de départ et la pose d'arrivée.

Le verdict distingue `NAVIGATION` (le robot n'est pas arrivé) de `PORTEE` (il est arrivé,
mais le bras n'atteint pas l'objet) : ce sont deux défauts différents, et les confondre
envoie chercher la panne au mauvais endroit.

Ce que cette mission ne fait pas : saisir la balle. Le bras simulé atteint 0,356 m à
hauteur de table ; une balle posée au sol est hors de portée, et le taux de saisie mesuré à
l'étape 5 est de 6/10. Annoncer « rapporte-la » sans cette réserve serait faux.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time

import rclpy
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from std_msgs.msg import String

from clawbot_sim.approche import (EPAULE_X, distance_dans_fenetre, distance_navigation_min,
                                  fenetre_compatible, fenetre_saisie, point_d_arret,
                                  pose_approche)

#: Hauteur du centre de la balle au sol (rayon 4 cm) : la hauteur de saisie.
HAUTEUR_BALLE_M = 0.04
#: Rayon de la balle-obstacle dans le monde `mission`.
RAYON_BALLE_M = 0.04
#: Écart maximal admis entre la balle vue et la balle réelle.
TOLERANCE_PERCEPTION_M = 0.10
MONDE = "mission"


def pose_modele(nom: str, monde: str = MONDE) -> tuple[float, float, float] | None:
    """Position réelle d'un modèle dans Gazebo : la vérité terrain de la mission."""
    try:
        sortie = subprocess.run(
            ["ign", "topic", "-e", "-t", f"/world/{monde}/pose/info", "-n", "1"],
            capture_output=True, text=True, timeout=10.0, check=False).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    bloc = re.search(rf'name:\s*"{nom}".*?position\s*\{{\s*x:\s*([-\d.e+]+)\s*y:\s*([-\d.e+]+)'
                     rf'\s*z:\s*([-\d.e+]+)', sortie, re.S)
    if not bloc:
        return None
    return tuple(float(g) for g in bloc.groups())


class Mission(Node):
    """Écoute la perception, envoie deux goals, mesure ce qui s'est passé."""

    def __init__(self) -> None:
        super().__init__("scenario_mission")
        self.balle: dict | None = None
        self.x = self.y = 0.0
        self.recu = 0
        self.sources: dict[str, int] = {}
        self.create_subscription(String, "/perception/balle", self._sur_balle, 10)
        self.create_subscription(Odometry, "/odom", self._sur_odom, 20)
        self.create_subscription(String, "/s1/reflex/decision", self._sur_decision, 20)
        self.client = ActionClient(self, NavigateToPose, "/navigate_to_pose")

    def _sur_balle(self, msg: String) -> None:
        try:
            self.balle = json.loads(msg.data)
        except ValueError:
            return

    def _sur_odom(self, msg: Odometry) -> None:
        self.x, self.y = msg.pose.pose.position.x, msg.pose.pose.position.y
        self.recu += 1

    def _sur_decision(self, msg: String) -> None:
        try:
            source = json.loads(msg.data).get("source", "?")
        except ValueError:
            return
        self.sources[source] = self.sources.get(source, 0) + 1

    def attendre(self, condition, limite_s: float) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.1)
            if condition():
                return True
        return False

    def goal(self, x: float, y: float, limite_s: float, lacet: float | None = None) -> bool:
        """Envoyer un goal ; `lacet` impose le cap d'arrivée quand il compte pour la suite.

        Sans cap imposé, le robot s'arrête dans l'orientation où il arrive : la pince se
        présente alors de travers et la saisie échoue pour une raison que la navigation
        aurait dû prévenir.
        """
        but = NavigateToPose.Goal()
        but.pose = PoseStamped()
        but.pose.header.frame_id = "map"
        but.pose.header.stamp = self.get_clock().now().to_msg()
        but.pose.pose.position.x = x
        but.pose.pose.position.y = y
        if lacet is None:
            but.pose.pose.orientation.w = 1.0
        else:
            but.pose.pose.orientation.z = math.sin(lacet / 2.0)
            but.pose.pose.orientation.w = math.cos(lacet / 2.0)
        envoi = self.client.send_goal_async(but)
        if not self.attendre(lambda: envoi.done(), 10.0):
            return False
        handle = envoi.result()
        if not handle.accepted:
            return False
        futur = handle.get_result_async()
        if not self.attendre(lambda: futur.done(), limite_s):
            return False
        # 4 = SUCCEEDED dans la sémantique des actions ROS 2. Rendre `futur.done()` comme un
        # succès confond « le goal s'est terminé » et « le goal a réussi » : un goal annulé
        # ou abandonné passait pour réussi, et inversement le harnais annonçait un échec
        # quand le délai expirait avant la fin réelle.
        return futur.result().status == 4


def main() -> int:
    """Point d'entrée : percevoir, aller, revenir, mesurer."""
    rclpy.init()
    noeud = Mission()
    try:
        if not noeud.attendre(lambda: noeud.recu > 5, 90.0):
            print("aucune odométrie : la base ne publie pas", file=sys.stderr)
            return 1
        if not noeud.attendre(lambda: noeud.balle is not None, 90.0):
            print("balle non détectée en 90 s (couleur ou profondeur absente)", file=sys.stderr)
            return 1
        vue = noeud.balle
        print(f"balle vue : distance {vue.get('distance_m')} m, position {vue.get('map')}")
        if "map" not in vue:
            print("position dans `map` absente : TF map->camera manquant", file=sys.stderr)
            return 1

        reelle = pose_modele("balle_rouge")
        if reelle is None:
            print("position réelle de la balle illisible", file=sys.stderr)
            return 1
        ecart = math.hypot(vue["map"]["x"] - reelle[0], vue["map"]["y"] - reelle[1])
        print(f"balle réelle : x={reelle[0]:+.3f} y={reelle[1]:+.3f} ; "
              f"écart de perception {ecart:.3f} m")

        depart = (noeud.x, noeud.y)
        # Le point d'arrêt n'est pas « un mètre avant la balle » : il est calculé pour que la
        # balle tombe dans la couronne atteignable du bras à sa hauteur réelle. Viser la
        # balle elle-même ferait rouler le robot dessus, et le planificateur refuserait une
        # cible occupée.
        rayon_min, rayon_max = fenetre_saisie(HAUTEUR_BALLE_M)
        fenetre = fenetre_compatible(HAUTEUR_BALLE_M, RAYON_BALLE_M)
        arret = point_d_arret(HAUTEUR_BALLE_M, RAYON_BALLE_M)
        if arret is None:
            # Aucune distance ne satisfait à la fois le bras et le planificateur : la balle
            # au sol est hors de portée tant que la détection d'obstacles reste active. On
            # s'arrête tout de même à la limite de navigation pour mesurer la navigation
            # elle-même, et le verdict dira la vérité sur la saisie.
            arret = distance_navigation_min(RAYON_BALLE_M)
            print(f"saisie au sol impossible : le bras atteint {rayon_max + EPAULE_X:.3f} m de "
                  f"la base, Nav2 interdit d'approcher à moins de {arret:.3f} m")
        else:
            print(f"fenêtre compatible navigation/bras : {fenetre[0]:.3f}–{fenetre[1]:.3f} m "
                  f"de la base ; arrêt au milieu")
        cible = pose_approche((reelle[0], reelle[1]), depart, HAUTEUR_BALLE_M,
                              distance_min_m=arret)
        print(f"point d'arrêt : x={cible[0]:+.3f} y={cible[1]:+.3f} lacet={cible[2]:+.3f} ; "
              f"balle attendue à {cible[3]:.3f} m de la base "
              f"(fenêtre de bras {rayon_min + EPAULE_X:.3f}–{rayon_max + EPAULE_X:.3f} m)")
        if not noeud.client.wait_for_server(timeout_sec=60.0):
            print("serveur /navigate_to_pose absent", file=sys.stderr)
            return 1
        aller = noeud.goal(cible[0], cible[1], 180.0, lacet=cible[2])
        distance_balle = math.hypot(noeud.x - reelle[0], noeud.y - reelle[1])
        print(f"approche : {'réussie' if aller else 'échouée'} ; balle à "
              f"{distance_balle:.3f} m du robot")

        retour = noeud.goal(depart[0], depart[1], 180.0)
        ecart_retour = math.hypot(noeud.x - depart[0], noeud.y - depart[1])
        print(f"retour : {'réussi' if retour else 'échoué'} ; écart au départ "
              f"{ecart_retour:.3f} m")
        print(f"sources du réflexe : {noeud.sources}")

        verdict = "OK"
        if ecart > TOLERANCE_PERCEPTION_M:
            verdict = "PERCEPTION"
        elif not aller or distance_balle > arret + 0.15:
            # Le critère de navigation est la distance d'arrêt calculée, pas une distance
            # ronde : « à moins d'un mètre » n'est pas un critère de préhension.
            verdict = "NAVIGATION"
        elif not distance_dans_fenetre(distance_balle, HAUTEUR_BALLE_M):
            # Arrivé, mais le bras n'atteint pas l'objet : c'est la géométrie qui bloque, pas
            # la navigation. Confondre les deux envoie chercher la panne au mauvais endroit.
            verdict = "PORTEE"
        elif not retour or ecart_retour > 0.20:
            verdict = "RETOUR"
        elif not noeud.sources.get("nav2"):
            verdict = "REFLEXE"
        print(f"verdict {verdict}")
        print(json.dumps({"perception_erreur_m": round(ecart, 3),
                          "approche": aller, "distance_balle_m": round(distance_balle, 3),
                          "retour": retour, "ecart_depart_m": round(ecart_retour, 3),
                          "sources": noeud.sources, "verdict": verdict}))
        return 0 if verdict == "OK" else 2
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
