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
"""Attend une mesure d'odométrie sans passer par le démon de la CLI ros2.

Le démon ros2 écoute sur la boucle locale. Avec `--network host`, un démon lancé par un
autre conteneur répond à la place du nôtre : `ros2 topic echo /odom` se tait alors que le
graphe est parfaitement sain, et un scénario croit que la base ne publie pas. Cette sonde
parle directement à rclpy — pas de démon, donc pas d'ambiguïté.

Sortie : 0 si une mesure arrive avant la limite, 1 sinon (avec la raison).
"""
import sys
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node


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

    def _sur_odom(self, msg: Odometry) -> None:
        """Mémorise la dernière position reçue."""
        self.recus += 1
        self.x = msg.pose.pose.position.x
        self.y = msg.pose.pose.position.y


def main() -> int:
    """Rend 0 dès la première mesure, 1 si le délai expire."""
    limite = float(sys.argv[1]) if len(sys.argv) > 1 else 90.0
    topic = sys.argv[2] if len(sys.argv) > 2 else "/odom"
    rclpy.init()
    noeud = Attente(topic)
    fin = time.monotonic() + limite
    try:
        while noeud.recus == 0 and time.monotonic() < fin:
            try:
                rclpy.spin_once(noeud, timeout_sec=0.2)
            except ExternalShutdownException:
                # `timeout` envoie SIGTERM : on rend un échec lisible plutôt qu'une trace.
                print(f"interrompu avant reception sur {topic}", file=sys.stderr)
                return 1
        if noeud.recus == 0:
            print(f"aucune odometrie sur {topic} apres {limite:.0f} s", file=sys.stderr)
            return 1
        print(f"odom recue : x={noeud.x:.4f} y={noeud.y:.4f} "
              f"({noeud.count_publishers(topic)} editeur(s))")
        return 0
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
