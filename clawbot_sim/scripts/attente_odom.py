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
"""Attend une odométrie ET un scan complet, sans passer par le démon de la CLI ros2.

Le démon ros2 écoute sur la boucle locale. Avec `--network host`, un démon lancé par un
autre conteneur répond à la place du nôtre : `ros2 topic echo /odom` se tait alors que le
graphe est parfaitement sain, et un scénario croit que la base ne publie pas. Cette sonde
parle directement à rclpy — pas de démon, donc pas d'ambiguïté.

Le LiDAR simulé rend parfois un scan tronqué (18 à 20 rayons valides sur 360, le mur avant
seul) : le réflexe refuse alors toute rotation et tout déplacement latéral — comportement
sûr, mais un scénario mesurerait un refus de capteur en croyant mesurer un déplacement.
Cette sonde exige donc aussi une couverture angulaire complète, et le dit quand elle ne
l'obtient pas.

Sortie : 0 si odométrie et scan complet arrivent avant la limite, 1 sinon (avec la raison).
"""
import math
import sys
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import LaserScan


class Attente(Node):
    """Compte les messages reçus sur un topic d'odométrie."""

    def __init__(self, topic: str) -> None:
        """Prépare l'abonnement, sans publier quoi que ce soit."""
        super().__init__("attente_odom")
        self.topic = topic
        self.recus = 0
        self.x = 0.0
        self.y = 0.0
        self.create_subscription(Odometry, topic, self._sur_odom, 20)
        self.valides = 0
        self.total = 0
        self.create_subscription(LaserScan, "/scan", self._sur_scan,
                                 rclpy.qos.qos_profile_sensor_data)

    def _sur_scan(self, msg: LaserScan) -> None:
        """Compte les rayons exploitables et la part de l'horizon qu'ils couvrent."""
        rayons = [r for r in msg.ranges if math.isfinite(r) and r > 0.0]
        self.valides = len(rayons)
        self.total = len(msg.ranges)

    def _sur_odom(self, msg: Odometry) -> None:
        """Mémorise la dernière position reçue."""
        self.recus += 1
        self.x = msg.pose.pose.position.x
        self.y = msg.pose.pose.position.y


def main() -> int:
    """Rend 0 dès la première mesure, 1 si le délai expire."""
    limite = float(sys.argv[1]) if len(sys.argv) > 1 else 90.0
    topic = sys.argv[2] if len(sys.argv) > 2 else "/odom"
    # Troisième argument : nombre de rayons exigé. Un scénario de bras ou de caméra n'a pas
    # besoin du LiDAR ; lui imposer un scan complet le fait échouer sur un défaut qui ne le
    # concerne pas. 0 = ne pas contrôler le scan.
    rayons_imposes = int(sys.argv[3]) if len(sys.argv) > 3 else None
    rclpy.init()
    noeud = Attente(topic)
    fin = time.monotonic() + limite
    try:
        # Un scan sain remplit la quasi-totalité des 360 rayons dans ce monde vide.
        seuil = (rayons_imposes if rayons_imposes is not None
                 else (0.9 * noeud.total if noeud.total else 324))
        while (noeud.recus == 0 or noeud.valides < seuil) and time.monotonic() < fin:
            try:
                rclpy.spin_once(noeud, timeout_sec=0.2)
            except ExternalShutdownException:
                # `timeout` envoie SIGTERM : on rend un échec lisible plutôt qu'une trace.
                print(f"interrompu : {noeud.recus} odom, {noeud.valides}/{noeud.total} "
                      f"rayons de scan", file=sys.stderr)
                return 1
        if noeud.recus == 0:
            # Mesure du 2026-12-31 : l'`OdometryPublisher` de Gazebo n'émet que lorsque la
            # pose du modèle change — au repos, l'éditeur existe et aucun message ne sort
            # (vérifié : aucun message en 6 s à l'arrêt, messages immédiats dès la première
            # consigne de vitesse). Exiger un message avant tout mouvement bloquait donc
            # tous les scénarios. On accepte « éditeur présent + scan complet » comme preuve
            # que la chaîne est vivante — le scan passe par le même pont — et le scénario
            # échoue explicitement si l'odométrie manque pendant le mouvement.
            editeurs = noeud.count_publishers(topic)
            if editeurs >= 1 and noeud.valides >= seuil:
                print(f"aucune odometrie au repos sur {topic} ({editeurs} editeur(s)) : "
                      f"l'odometrie Gazebo n'emet qu'en mouvement ; "
                      f"scan {noeud.valides}/{noeud.total} rayons")
                return 0
            print(f"aucune odometrie sur {topic} apres {limite:.0f} s "
                  f"({editeurs} editeur(s), {noeud.valides}/{noeud.total} rayons)",
                  file=sys.stderr)
            return 1
        if noeud.valides < seuil:
            print(f"scan tronque : {noeud.valides}/{noeud.total} rayons valides "
                  f"(seuil {seuil:.0f}) — le reflexe refusera rotation et lateral",
                  file=sys.stderr)
            return 1
        print(f"odom recue : x={noeud.x:.4f} y={noeud.y:.4f} "
              f"({noeud.count_publishers(topic)} editeur(s)) ; "
              f"scan {noeud.valides}/{noeud.total} rayons")
        return 0
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
