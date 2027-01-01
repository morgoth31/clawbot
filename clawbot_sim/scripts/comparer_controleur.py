#!/usr/bin/env python3
"""Compare un contrôleur Nav2 sur des trajets courts. Commence par un test de SENS.

Le 2027-01-01, sur un banc RoboStack, MPPI partait exactement à l'opposé du but sur tous les
axes, sans erreur. Aucune mesure de durée n'a de sens avant d'avoir vérifié le sens.

Usage : SLAM + Nav2 lancés (`exploration.launch.py controleur:=rpp|mppi`), robot dégagé de
1 m, puis `python3 comparer_controleur.py <nom> --sortie mesure.json`. Code 1 si non conforme.
"""
import argparse
import json
import math
import sys
import time

import rclpy
from nav2_msgs.action import NavigateToPose
from rclpy.action import ActionClient
from rclpy.parameter import Parameter
from rclpy.time import Time
from tf2_ros import Buffer, TransformException, TransformListener

ECART_MAX_M, DELAI_S = 0.12, 90.0
# (nom, avance, gauche) en mètres, dans le repère du robot au départ ; cap conservé.
TRAJETS = (("gauche", 0.0, 0.6), ("retour_1", 0.0, 0.0), ("avant", 0.6, 0.0),
           ("retour_2", 0.0, 0.0), ("diagonale", 0.5, -0.5), ("retour_3", 0.0, 0.0))


def angle(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def but_absolu(depart, avance: float, gauche: float):
    x, y, cap = depart
    return (x + avance * math.cos(cap) - gauche * math.sin(cap),
            y + avance * math.sin(cap) + gauche * math.cos(cap), cap)


def bon_sens(avant, apres, but) -> bool:
    """Le déplacement mesuré se rapproche-t-il du but ?"""
    return math.dist(apres[:2], but[:2]) < math.dist(avant[:2], but[:2])


class Banc:
    def __init__(self) -> None:
        self.n = rclpy.create_node("comparer_controleur", parameter_overrides=[
            Parameter("use_sim_time", value=True)])
        self.tampon = Buffer()
        self.ecoute = TransformListener(self.tampon, self.n)
        self.action = ActionClient(self.n, NavigateToPose, "navigate_to_pose")

    def tourner(self, duree: float) -> None:
        fin = time.monotonic() + duree
        while time.monotonic() < fin:
            rclpy.spin_once(self.n, timeout_sec=0.05)

    def pose(self):
        for _ in range(100):
            self.tourner(0.05)
            try:
                t = self.tampon.lookup_transform("map", "base_link", Time()).transform
            except TransformException:
                continue
            return (t.translation.x, t.translation.y,
                    2 * math.atan2(t.rotation.z, t.rotation.w))
        raise RuntimeError("map -> base_link absente")

    def aller(self, nom: str, but) -> dict:
        b = NavigateToPose.Goal()
        b.pose.header.frame_id = "map"
        b.pose.pose.position.x, b.pose.pose.position.y = but[0], but[1]
        b.pose.pose.orientation.z = math.sin(but[2] / 2)
        b.pose.pose.orientation.w = math.cos(but[2] / 2)
        depart, t0 = self.pose(), self.n.get_clock().now()
        futur = self.action.send_goal_async(b)
        rclpy.spin_until_future_complete(self.n, futur, timeout_sec=10)
        poignee = futur.result()
        if poignee is None or not poignee.accepted:
            return {"trajet": nom, "statut": "REFUSE"}
        fin, precedente = poignee.get_result_async(), depart
        chemin = cap_max = 0.0
        sens, debut = None, time.monotonic()
        while not fin.done() and time.monotonic() - debut < DELAI_S:
            p = self.pose()
            chemin += math.dist(p[:2], precedente[:2])
            cap_max = max(cap_max, abs(angle(p[2] - depart[2])))
            precedente = p
            if sens is None and math.dist(p[:2], depart[:2]) > 0.10:
                sens = bon_sens(depart, p, but)
                if not sens:
                    poignee.cancel_goal_async()
                    self.tourner(1.0)
                    return {"trajet": nom, "statut": "MAUVAIS_SENS"}
        if not fin.done():
            poignee.cancel_goal_async()
        duree = (self.n.get_clock().now() - t0).nanoseconds / 1e9
        self.tourner(1.0)
        p = self.pose()
        ecart = math.dist(p[:2], but[:2])
        atteint = fin.done() and fin.result().status == 4
        return {"trajet": nom, "statut": "CONFORME" if atteint and ecart <= ECART_MAX_M
                else "NON_CONFORME", "duree_s": round(duree, 1), "chemin_m": round(chemin, 2),
                "rotation_max_deg": round(math.degrees(cap_max), 1),
                "ecart_cm": round(100 * ecart, 1),
                "ecart_cap_deg": round(math.degrees(angle(p[2] - but[2])), 1)}


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("nom")
    a.add_argument("--sortie", default="")
    o = a.parse_args()
    rclpy.init()
    banc, mesures = Banc(), []
    if not banc.action.wait_for_server(timeout_sec=60):
        print("navigate_to_pose absente", file=sys.stderr)
        return 1
    banc.tourner(3.0)
    depart = banc.pose()
    for nom, avance, gauche in TRAJETS:
        mesures.append(banc.aller(nom, but_absolu(depart, avance, gauche)))
        print(json.dumps(mesures[-1], ensure_ascii=False), flush=True)
        if mesures[-1]["statut"] == "MAUVAIS_SENS":
            break
    if o.sortie:
        with open(o.sortie, "w", encoding="utf-8") as f:
            json.dump({"controleur": o.nom, "mesures": mesures}, f, ensure_ascii=False, indent=1)
    return 0 if all(m["statut"] == "CONFORME" for m in mesures) else 1


if __name__ == "__main__":
    sys.exit(main())
