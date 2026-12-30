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
"""Diagnostic de l'abandon de Nav2 près de l'objectif.

Le symptôme à instruire : le robot s'arrête à une dizaine de centimètres du but et Nav2
abandonne. Deux mécanismes produisent ce symptôme et ils n'ont pas le même correctif :

1. **le contrôleur de progression** — `SimpleProgressChecker` exige un déplacement de
   `required_movement_radius` dans `movement_time_allowance` ; quand le but est à moins de ce
   rayon, le robot peut avancer correctement et échouer quand même ;
2. **la couche d'obstacles** — la balle est un obstacle marqué, entouré d'une inflation ;
   si le but tombe dans une cellule létale ou inscrite, le contrôleur n'a aucune trajectoire
   valide et s'arrête à la limite de l'inflation.

Ce script ne corrige rien : il mesure. Il envoie un goal à une distance choisie de la balle,
enregistre l'odométrie, lit le coût de la carte globale autour du but, et rend le motif
d'abandon tel que le serveur d'action le rapporte — pas tel qu'on l'imagine.
"""
from __future__ import annotations

import argparse
import json
import math
import sys

import rclpy
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger

#: Coût à partir duquel Nav2 considère une cellule comme inscrite (`INSCRIBED_INFLATED_OBSTACLE`).
COUT_INSCRIT = 253
#: Coût d'une cellule létale.
COUT_LETAL = 254


class Diagnostic(Node):
    """Mesure ce que fait Nav2 quand le but est proche de la balle."""

    def __init__(self) -> None:
        super().__init__("diagnostic_approche")
        self.balle: dict | None = None
        self.x = self.y = self.lacet = 0.0
        self.recus = 0
        self.trace: list[tuple[float, float]] = []
        self.carte: OccupancyGrid | None = None
        self.etat_s1 = ""
        self.create_subscription(String, "/perception/balle", self._sur_balle, 10)
        self.create_subscription(Odometry, "/odom", self._sur_odom, 20)
        self.create_subscription(OccupancyGrid, "/global_costmap/costmap", self._sur_carte, 1)
        self.create_subscription(String, "/safety/state", self._sur_etat, 10)
        self.client = ActionClient(self, NavigateToPose, "/navigate_to_pose")

    def _sur_balle(self, msg: String) -> None:
        try:
            self.balle = json.loads(msg.data)
        except ValueError:
            return

    def _sur_odom(self, msg: Odometry) -> None:
        self.x = msg.pose.pose.position.x
        self.y = msg.pose.pose.position.y
        q = msg.pose.pose.orientation
        self.lacet = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.recus += 1
        if self.recus % 5 == 0:
            self.trace.append((self.x, self.y))

    def _sur_carte(self, msg: OccupancyGrid) -> None:
        self.carte = msg

    def _sur_etat(self, msg: String) -> None:
        self.etat_s1 = msg.data

    def armer(self, limite_s: float = 120.0) -> tuple[bool, str]:
        """PBIT puis armement autonome : sans armement, S1 tient la base à zéro.

        La séquence est celle du harnais de déplacement : le PBIT d'abord (il exige des
        capteurs frais), l'armement ensuite, puis l'attente de l'état publié — un service
        qui répond n'est pas un état qui suit.
        """
        if not self.attendre(lambda: self.recus > 5, limite_s):
            return False, "aucune odométrie"
        for nom in ("/safety/complete_pbit", "/safety/arm_autonomous"):
            client = self.create_client(Trigger, nom)
            if not client.wait_for_service(timeout_sec=30.0):
                return False, f"service {nom} absent"
            futur = client.call_async(Trigger.Request())
            fin = __import__("time").monotonic() + 30.0
            while not futur.done() and __import__("time").monotonic() < fin:
                rclpy.spin_once(self, timeout_sec=0.05)
            if not futur.done() or not futur.result().success:
                motif = futur.result().message if futur.done() else "délai dépassé"
                return False, f"{nom} : {motif}"
        if not self.attendre(lambda: "ARMED_AUTONOMOUS" in self.etat_s1, 10.0):
            return False, f"S1 n'annonce pas ARMED_AUTONOMOUS (état : {self.etat_s1[:100]})"
        return True, "armé"

    def attendre(self, condition, limite_s: float) -> bool:
        fin = __import__("time").monotonic() + limite_s
        while __import__("time").monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.1)
            if condition():
                return True
        return False

    def cout_autour(self, x: float, y: float, rayon_m: float) -> dict:
        """Coûts de la carte globale autour d'un point : le but est-il praticable ?"""
        if self.carte is None:
            return {"erreur": "aucune carte globale reçue"}
        carte = self.carte
        res = carte.info.resolution
        ox, oy = carte.info.origin.position.x, carte.info.origin.position.y
        largeur, hauteur = carte.info.width, carte.info.height
        i0 = int((x - rayon_m - ox) / res)
        i1 = int((x + rayon_m - ox) / res) + 1
        j0 = int((y - rayon_m - oy) / res)
        j1 = int((y + rayon_m - oy) / res) + 1
        létales = inscrites = libres = 0
        cout_max = -1
        for j in range(max(0, j0), min(hauteur, j1)):
            for i in range(max(0, i0), min(largeur, i1)):
                cx = ox + (i + 0.5) * res
                cy = oy + (j + 0.5) * res
                if math.hypot(cx - x, cy - y) > rayon_m:
                    continue
                cout = carte.data[j * largeur + i]
                cout_max = max(cout_max, cout)
                if cout >= COUT_LETAL:
                    létales += 1
                elif cout >= COUT_INSCRIT:
                    inscrites += 1
                else:
                    libres += 1
        ig, jg = int((x - ox) / res), int((y - oy) / res)
        cout_but = -1
        if 0 <= ig < largeur and 0 <= jg < hauteur:
            cout_but = carte.data[jg * largeur + ig]
        return {"cout_au_but": cout_but, "cout_max": cout_max, "cellules_letales": létales,
                "cellules_inscrites": inscrites, "cellules_libres": libres,
                "resolution_m": res}


def main() -> int:
    """Point d'entrée : un goal, une mesure, un verdict de mécanisme."""
    parseur = argparse.ArgumentParser(description="Diagnostic de l'abandon près du but")
    parseur.add_argument("--distance", type=float, default=0.30,
                         help="distance visée entre le robot et la balle, en m")
    parseur.add_argument("--limite", type=float, default=180.0,
                         help="budget du goal, en secondes")
    parseur.add_argument("--armer", action="store_true",
                         help="faire le PBIT et armer S1 avant le goal")
    arguments = parseur.parse_args()

    rclpy.init()
    noeud = Diagnostic()
    resultat: dict = {"distance_visee_m": arguments.distance}
    try:
        if not noeud.attendre(lambda: noeud.recus > 5, 90.0):
            print("aucune odométrie", file=sys.stderr)
            return 1
        # Attendre une détection *avec* sa position dans `map` : la perception publie dès
        # qu'elle voit la balle, et les premières détections précèdent l'arrivée du TF de
        # SLAM — s'arrêter à la première ferait conclure à un défaut de perception alors
        # qu'on aurait lu un message d'une seconde trop tôt.
        if not noeud.attendre(lambda: noeud.balle is not None and "map" in noeud.balle, 150.0):
            print("balle non détectée dans `map`", file=sys.stderr)
            return 1
        balle = noeud.balle
        bx, by = balle["map"]["x"], balle["map"]["y"]
        depart = (noeud.x, noeud.y)
        dx, dy = bx - depart[0], by - depart[1]
        norme = math.hypot(dx, dy)
        cible = (bx - arguments.distance * dx / norme, by - arguments.distance * dy / norme)
        resultat.update({"balle": [bx, by], "depart": list(depart), "but": list(cible),
                         "distance_reelle_depart_m": round(norme, 3)})

        if arguments.armer:
            ok, message = noeud.armer()
            resultat["armement"] = message
            print(f"armement : {'OK' if ok else 'ÉCHEC'} — {message}", file=sys.stderr)
            if not ok:
                print(json.dumps(resultat, ensure_ascii=False))
                return 1
        if not noeud.client.wait_for_server(timeout_sec=60.0):
            print("serveur /navigate_to_pose absent", file=sys.stderr)
            return 1
        but = NavigateToPose.Goal()
        but.pose = PoseStamped()
        but.pose.header.frame_id = "map"
        but.pose.header.stamp = noeud.get_clock().now().to_msg()
        but.pose.pose.position.x, but.pose.pose.position.y = cible
        but.pose.pose.orientation.w = 1.0
        envoi = noeud.client.send_goal_async(but)
        if not noeud.attendre(lambda: envoi.done(), 15.0):
            print("envoi du goal sans réponse", file=sys.stderr)
            return 1
        handle = envoi.result()
        resultat["accepte"] = bool(handle.accepted)
        if not handle.accepted:
            print(json.dumps(resultat, ensure_ascii=False))
            return 2
        futur = handle.get_result_async()
        noeud.attendre(lambda: futur.done(), arguments.limite)

        statut = futur.result().status if futur.done() else None
        reponse = futur.result().result if futur.done() else None
        # 4 = SUCCEEDED, 5 = CANCELED, 6 = ABORTED (sémantique action ROS 2).
        distance_but = math.hypot(noeud.x - cible[0], noeud.y - cible[1])
        distance_balle = math.hypot(noeud.x - bx, noeud.y - by)
        resultat.update({
            "statut_action": statut,
            "statut_libelle": {4: "SUCCEEDED", 5: "CANCELED", 6: "ABORTED"}.get(statut, "TIMEOUT"),
            "distance_au_but_m": round(distance_but, 3),
            "distance_a_la_balle_m": round(distance_balle, 3),
            "etat_s1": noeud.etat_s1[:120],
            "carte_but": noeud.cout_autour(cible[0], cible[1], 0.15),
            "carte_balle": noeud.cout_autour(bx, by, 0.10),
            "points_de_trace": len(noeud.trace),
        })
        if reponse is not None:
            resultat["champs_resultat"] = [f for f in reponse.get_fields_and_field_types()]
        print(json.dumps(resultat, ensure_ascii=False, indent=2))
        return 0 if statut == 4 else 2
    finally:
        if rclpy.ok():
            rclpy.shutdown()
        noeud.destroy_node()


if __name__ == "__main__":
    sys.exit(main())
