#!/usr/bin/env python3
"""B.9 — la pince, par la chaîne gardée : trois poses du bras, ouverture et fermeture.

La sonde d'origine vivait dans `.carto/`, non versionnée ; `scenario_pince.py` (la saisie) a été
lancé à sa place le 2027-01-01. Dix contrôles : 1 fermeture initiale, puis pour chaque pose
l'arrivée du bras, l'ouverture et la fermeture. Les SIX articulations de la pince sont comparées
à l'angle demandé (moteur × multiplicateur de la description), jamais à « ça a bougé ».

Usage : python3 sonde_b9.py mesure.json  (robot désarmé ou armé, base immobile, pince vide)
"""
import json
import math
import sys
import time

import rclpy
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectoryPoint

from clawbot_sim.mimic_pince import multiplicateurs

AXES = [f"arm_joint{i}" for i in range(1, 6)]
POSES = {"transport": [0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0],
         "home": [0.0] * 5, "devant": [0.35, -0.30, 0.20, 0.0, 0.0]}
OUVERTE, FERMEE = -0.8, 0.0
# Le servo reçoit des degrés entiers : 3 degrés pour le bras, 0,03 rad pour la pince (3,5 degrés
# de servo). La sonde d'origine parlait au contrôleur en radians, d'où ses 0,005 rad.
TOLERANCE_BRAS, TOLERANCE_PINCE = math.radians(3.0), 0.03


def ecarts(demande: dict, mesure: dict) -> dict:
    return {n: round(abs(mesure.get(n, math.inf) - v), 4) for n, v in demande.items()}


class Sonde:
    def __init__(self):
        self.n = rclpy.create_node("sonde_b9")
        self.q, self.mult = {}, {}
        self.n.create_subscription(JointState, "/joint_states",
                                   lambda m: self.q.update(zip(m.name, m.position)), 20)
        self.n.create_subscription(
            String, "/robot_description",
            lambda m: self.mult.update(multiplicateurs(m.data)),
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.a = {g: ActionClient(self.n, FollowJointTrajectory,
                                  f"{g}_controller/follow_joint_trajectory")
                  for g in ("arm", "grip")}

    def attendre(self, cond, delai):
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            rclpy.spin_once(self.n, timeout_sec=0.05)
            if cond():
                return True
        return False

    def controle(self, nom, groupe, demande, tolerance):
        noms = AXES if groupe == "arm" else ["grip_joint"]
        but = FollowJointTrajectory.Goal()
        but.trajectory.joint_names = noms
        p = JointTrajectoryPoint(positions=[float(demande[x]) for x in noms])
        p.time_from_start.sec = 3
        but.trajectory.points = [p]
        envoi = self.a[groupe].send_goal_async(but)
        code, texte = None, "but refusé ou sans réponse"
        if self.attendre(envoi.done, 10) and envoi.result().accepted:
            res = envoi.result().get_result_async()
            if self.attendre(res.done, 45):
                code, texte = int(res.result().result.error_code), res.result().result.error_string
        self.attendre(lambda: max(ecarts(demande, self.q).values()) <= tolerance, 8.0)
        self.attendre(lambda: False, 1.0)
        e = ecarts(demande, self.q)
        r = {"controle": nom, "error_code": code, "error_string": texte, "ecarts_rad": e,
             "ecart_max_rad": max(e.values()), "conforme": code == 0 and max(e.values()) <= tolerance}
        print(nom, "OK" if r["conforme"] else "ECHEC", r["ecart_max_rad"], texte, flush=True)
        return r

    def pince(self, nom, q):
        return self.controle(nom, "grip", {"grip_joint": q, **{n: m * q for n, m in self.mult.items()}},
                             TOLERANCE_PINCE)


def main():
    rclpy.init()
    s, res = Sonde(), []
    pret = (all(c.wait_for_server(timeout_sec=60) for c in s.a.values())
            and s.attendre(lambda: len(s.mult) == 5 and "grip_joint" in s.q, 30))
    if pret:
        res.append(s.pince("fermeture initiale", FERMEE))
        for nom, q in POSES.items():
            res.append(s.controle(f"{nom} : bras", "arm", dict(zip(AXES, q)), TOLERANCE_BRAS))
            res.append(s.pince(f"{nom} : ouverture", OUVERTE))
            res.append(s.pince(f"{nom} : fermeture", FERMEE))
    bon = sum(r["conforme"] for r in res)
    bilan = {"bareme": f"{bon}/10", "statut": "CONFORME" if bon == 10 else "NON_CONFORME",
             "chaine_prete": pret, "controles": res}
    print(bilan["bareme"], bilan["statut"])
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as f:
            json.dump(bilan, f, ensure_ascii=False, indent=1)
    return 0 if bon == 10 else 1


if __name__ == "__main__":
    sys.exit(main())
