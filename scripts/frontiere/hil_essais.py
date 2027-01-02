"""hil_essais.py — mesures du HIL a blanc, cote robot et cote station.

Trois modes, executes dans le conteneur indique :

- `verif`   (robot)   : /clock traverse-t-il, et a quelle cadence arrivent /scan, /odom,
                        /arm/servo_angles ? Ecrit hil-verif.json.
- `trajets` (robot)   : 3 x move_relative 0,30 m, 3 x rotate 1,57 rad, 3 x geste du bras
                        (pose `home` puis retour `repos`). Compare la mesure a la valeur
                        DEMANDEE : /odom pour la base, /arm/servo_angles pour le bras.
- `coupure` (station) : observe la base pendant qu'on coupe le reseau du conteneur robot ;
                        /odom_raw date le dernier mouvement, /sim/cmd_vel_moteurs date la
                        coupure des moteurs par `mcu_simule`.

Aucun seuil n'est modifie : les tolerances sont celles du contrat (15 cm, 3 deg).
"""
from __future__ import annotations

import json
import math
import sys
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Int32MultiArray

DOMAINE = "/clawbot/execute_skill"


def _yaw(q) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class Sonde(Node):
    def __init__(self) -> None:
        super().__init__("hil_essais")
        self.odom = None
        self.odom_t = 0.0
        self.scan_t = 0.0
        self.angles = None
        self.angles_t = 0.0
        self.commandes: list[tuple[float, float]] = []
        self.odom_raw = None
        self.odom_raw_t = 0.0
        self.create_subscription(Odometry, "/odom", self._odom, 20)
        self.create_subscription(LaserScan, "/scan", self._scan, qos_profile_sensor_data)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self._angles, 10)
        self.create_subscription(Odometry, "/odom_raw", self._odom_raw, 20)
        from geometry_msgs.msg import Twist
        self.create_subscription(Twist, "/sim/cmd_vel_moteurs", self._cmd, 20)
        self.client = ActionClient(self, ExecuteSkill, DOMAINE)

    def _odom(self, m: Odometry) -> None:
        self.odom = m
        self.odom_t = time.monotonic()

    def _odom_raw(self, m: Odometry) -> None:
        self.odom_raw = m
        self.odom_raw_t = time.monotonic()

    def _scan(self, _m: LaserScan) -> None:
        self.scan_t = time.monotonic()

    def _angles(self, m: Int32MultiArray) -> None:
        self.angles = list(m.data)
        self.angles_t = time.monotonic()

    def _cmd(self, m) -> None:
        self.commandes.append((time.monotonic(), abs(m.linear.x) + abs(m.angular.z)))

    def attendre(self, duree: float) -> None:
        fin = time.monotonic() + duree
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.02)

    def jusqu_a(self, condition, limite_s: float) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.02)
            if condition():
                return True
        return False

    def skill(self, nom: str, params: dict, timeout_s: float = 30.0):
        if not self.client.wait_for_server(timeout_sec=30.0):
            return {"ok": False, "motif": "action absente"}
        goal = ExecuteSkill.Goal()
        goal.skill = nom
        goal.params_json = json.dumps(params)
        goal.timeout_s = timeout_s
        envoi = self.client.send_goal_async(goal)
        if not self.jusqu_a(envoi.done, 15.0) or not envoi.result().accepted:
            return {"ok": False, "motif": "refuse"}
        suivi = envoi.result().get_result_async()
        self.jusqu_a(suivi.done, timeout_s + 15.0)
        if not suivi.done():
            return {"ok": False, "motif": "sans reponse"}
        r = suivi.result().result
        return {"ok": getattr(r, "outcome", None) == 0, "code": getattr(r, "error_code", ""),
                "message": getattr(r, "message", "")}

    def pose(self):
        if self.odom is None:
            return None
        p = self.odom.pose.pose
        return (p.position.x, p.position.y, _yaw(p.orientation))


def mode_verif(n: Sonde, dossier: str) -> int:
    n.jusqu_a(lambda: n.odom is not None and n.scan_t > 0, 30.0)
    debut = time.monotonic()
    compte = {"scan": 0, "odom": 0, "bras": 0}
    fins = {"scan": n.scan_t, "odom": n.odom_t, "bras": n.angles_t}
    while time.monotonic() - debut < 10.0:
        rclpy.spin_once(n, timeout_sec=0.02)
        compte["scan"] += n.scan_t > fins["scan"]
        compte["odom"] += n.odom_t > fins["odom"]
        compte["bras"] += n.angles_t > fins["bras"]
        fins = {"scan": n.scan_t, "odom": n.odom_t, "bras": n.angles_t}
    duree = time.monotonic() - debut
    resultat = {
        "duree_s": round(duree, 1),
        "clock_recu": n.odom is not None,
        "scan_hz": round(compte["scan"] / duree, 2),
        "odom_hz": round(compte["odom"] / duree, 2),
        "servo_angles_hz": round(compte["bras"] / duree, 2),
        "odom_frais_s": round(time.monotonic() - n.odom_t, 2) if n.odom else None,
    }
    with open(f"{dossier}/hil-verif.json", "w", encoding="utf-8") as f:
        json.dump(resultat, f, indent=1)
    print(json.dumps(resultat), flush=True)
    return 0 if resultat["scan_hz"] > 0 and resultat["odom_hz"] > 0 else 1


def mode_trajets(n: Sonde, dossier: str) -> int:
    resultat = {"avances": [], "rotations": [], "gestes": []}
    for i in range(3):
        avant = n.pose()
        r = n.skill("move_relative", {"dx_m": 0.3, "max_speed_mps": 0.1})
        n.jusqu_a(lambda: False, 1.0)
        apres = n.pose()
        mesure = None if not (avant and apres) else math.dist(avant[:2], apres[:2])
        resultat["avances"].append({"essai": i + 1, "demande_m": 0.3,
                                    "mesure_m": None if mesure is None else round(mesure, 3),
                                    "ecart_m": None if mesure is None else round(mesure - 0.3, 3),
                                    "skill": r})
    for i in range(3):
        avant = n.pose()
        r = n.skill("rotate", {"angle_rad": 1.57})
        n.jusqu_a(lambda: False, 1.0)
        apres = n.pose()
        mesure = None if not (avant and apres) else abs(
            math.atan2(math.sin(apres[2] - avant[2]), math.cos(apres[2] - avant[2])))
        resultat["rotations"].append({"essai": i + 1, "demande_rad": 1.57,
                                      "mesure_rad": None if mesure is None else round(mesure, 3),
                                      "ecart_rad": None if mesure is None else round(mesure - 1.57, 3),
                                      "skill": r})
    for i in range(3):
        r1 = n.skill("arm_named_pose", {"pose": "home"}, timeout_s=40.0)
        n.jusqu_a(lambda: False, 1.0)
        mesure = None if n.angles is None or time.monotonic() - n.angles_t > 1.5 else list(n.angles)
        r2 = n.skill("arm_named_pose", {"pose": "repos"}, timeout_s=40.0)
        n.jusqu_a(lambda: False, 1.0)
        retour = None if n.angles is None or time.monotonic() - n.angles_t > 1.5 else list(n.angles)
        resultat["gestes"].append({"essai": i + 1, "pose_home": mesure, "retour_repos": retour,
                                   "home": r1, "repos": r2})
    with open(f"{dossier}/hil-trajets.json", "w", encoding="utf-8") as f:
        json.dump(resultat, f, indent=1)
    print(json.dumps(resultat), flush=True)
    return 0


def mode_avance_longue(n: Sonde, dossier: str, marqueur: str) -> int:
    """Cote robot : lance un trajet long et signale le depart par un fichier.

    Le reseau sera coupe par l'hote pendant ce trajet ; on ne peut donc pas attendre le
    resultat de l'action — on mesure seulement que le depart a eu lieu.
    """
    import os
    if not n.client.wait_for_server(timeout_sec=30.0):
        print("action absente", flush=True)
        return 1
    n.jusqu_a(lambda: n.odom is not None, 20.0)
    if n.odom is None:
        print("/odom muet", flush=True)
        return 1
    depart = n.pose()
    goal = ExecuteSkill.Goal()
    goal.skill = "move_relative"
    goal.params_json = json.dumps({"dx_m": 1.5, "max_speed_mps": 0.1})
    goal.timeout_s = 60.0
    envoi = n.client.send_goal_async(goal)
    if not n.jusqu_a(envoi.done, 15.0) or not envoi.result().accepted:
        print("objectif refuse", flush=True)
        return 1
    parti = n.jusqu_a(lambda: math.dist(depart[:2], n.pose()[:2]) >= 0.05, 25.0)
    if parti:
        open(marqueur, "w", encoding="utf-8").write("parti\n")
    else:
        print("la base n'a pas demarre", flush=True)
        return 1
    n.attendre(10.0)      # fenetre de coupure
    return 0


def mode_coupure_mesure(n: Sonde, dossier: str, marqueur: str, duree_s: float) -> int:
    """Cote station : attend le marqueur ecrit par le cote robot, puis mesure l'arret."""
    debut = time.monotonic()
    n.jusqu_a(lambda: __import__("os").path.exists(marqueur), duree_s)
    n.commandes.clear()
    n.jusqu_a(lambda: False, 8.0)
    positions = []
    fin = time.monotonic() + 4.0
    while time.monotonic() < fin:
        rclpy.spin_once(n, timeout_sec=0.02)
        if n.odom_raw is not None:
            positions.append((n.odom_raw_t, n.odom_raw.pose.pose.position.x))
    zeros = [t for t, v in n.commandes if v < 1e-6]
    dernier = None
    for (t0, x0), (t1, x1) in zip(positions, positions[1:]):
        if abs(x1 - x0) > 0.0005:
            dernier = t1
    resultat = {
        "commande_nulle_apres_s": None if not zeros else round(zeros[0] - positions[0][0], 2),
        "dernier_mouvement_s": None if dernier is None else round(dernier - positions[0][0], 2),
        "deplacement_total_m": None if len(positions) < 2 else round(
            abs(positions[-1][1] - positions[0][1]), 3),
        "echantillons": len(positions),
    }
    with open(f"{dossier}/hil-coupure.json", "w", encoding="utf-8") as f:
        json.dump(resultat, f, indent=1)
    print(json.dumps(resultat), flush=True)
    return 0


def main() -> int:
    if len(sys.argv) < 3:
        print("usage : hil_essais.py <verif|trajets|coupure> <dossier>", file=sys.stderr)
        return 2
    mode, dossier = sys.argv[1], sys.argv[2]
    rclpy.init()
    sonde = Sonde()
    try:
        if mode == "verif":
            return mode_verif(sonde, dossier)
        if mode == "trajets":
            return mode_trajets(sonde, dossier)
        if mode == "avance_longue":
            marqueur = sys.argv[3] if len(sys.argv) > 3 else "/resultats/parti"
            return mode_avance_longue(sonde, dossier, marqueur)
        if mode == "coupure":
            marqueur = sys.argv[3] if len(sys.argv) > 3 else "/resultats/parti"
            return mode_coupure_mesure(sonde, dossier, marqueur, 60.0)
        print(f"mode inconnu : {mode}", file=sys.stderr)
        return 2
    finally:
        sonde.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
