"""Mesures du HIL à blanc. Chaque mode rend 0 seulement si son critère est tenu.

  echo     (station) : renvoie /hil/ping sur /hil/pong, pour mesurer l'aller-retour.
  latence  (robot)   : 60 s d'aller-retour à 50 Hz, plus les cadences reçues.
  trajets  (robot)   : 3 avances, 3 rotations, 3 gestes du bras, comparés à la DEMANDE.
  avance   (robot)   : trajet long ; le réseau est coupé pendant qu'il roule.
  releve   (station) : enregistre positions et commandes moteurs, avant ET après la coupure.
  bilan    (partout) : délai d'arrêt, calculé sur ce relevé et l'heure exacte de la coupure.

Les heures sont en `time.time()` : les deux conteneurs et l'hôte partagent la même horloge.
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

TOLERANCE_M, TOLERANCE_RAD, TOLERANCE_BRAS_DEG = 0.03, math.radians(3.0), 3.0
IMMOBILE_M = 0.005              # déplacement admis une fois la base arrêtée
ARRET_MAX_S = 2.0               # au-delà, la base n'a pas été coupée par la carte moteurs
TRANSPORT = (0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0)
GESTE_RAD = 0.4                 # rotation du premier axe, bras replié


def ecrire(dossier, nom, contenu) -> None:
    Path(dossier, nom).write_text(json.dumps(contenu, indent=1, ensure_ascii=False) + "\n",
                                  encoding="utf-8")


def analyser_coupure(positions, commandes, avant_s, apres_s) -> dict:
    """Logique pure. `positions` : [t, x, y] ; `commandes` : [t, vitesse] ; coupure dans
    l'intervalle [avant_s, apres_s], mesuré par l'hôte autour de la commande réseau."""
    veille = [p for p in positions if avant_s - 1.0 <= p[0] <= avant_s]
    suite = [p for p in positions if p[0] >= avant_s]
    if len(veille) < 2 or len(suite) < 10:
        return {"valide": False, "motif": "relevé trop court autour de la coupure"}
    vitesse = math.dist(veille[0][1:], veille[-1][1:]) / (veille[-1][0] - veille[0][0])
    if vitesse < 0.03:
        return {"valide": False, "motif": f"base à {vitesse:.3f} m/s : rien à interrompre"}
    final = suite[-1]
    # Dernier instant où la base est encore à plus de 1 mm de sa position finale.
    mobiles = [p[0] for p in suite if math.dist(p[1:], final[1:]) > 0.001]
    arret = max(mobiles) if mobiles else avant_s
    fin = [p for p in suite if p[0] >= final[0] - 3.0]
    reste = max(math.dist(p[1:], final[1:]) for p in fin)
    nuls = [t for t, v in commandes if t >= avant_s and v < 1e-6]
    return {"valide": True, "vitesse_avant_mps": round(vitesse, 3),
            "delai_arret_s": round(arret - apres_s, 2),
            "incertitude_s": round(apres_s - avant_s, 2),
            "zero_moteurs_s": round(nuls[0] - apres_s, 2) if nuls else None,
            "glissement_m": round(math.dist(suite[0][1:], final[1:]), 3),
            "mouvement_3_dernieres_s_m": round(reste, 4),
            "conforme": reste <= IMMOBILE_M and arret - apres_s <= ARRET_MAX_S}


def bilan(dossier, essai) -> int:
    releve = json.loads(Path(dossier, f"releve-{essai}.json").read_text(encoding="utf-8"))
    avant, apres = (float(v) for v in
                    Path(dossier, f"coupe-{essai}.txt").read_text(encoding="utf-8").split())
    r = {"essai": int(essai),
         **analyser_coupure(releve["positions"], releve["commandes"], avant, apres)}
    ecrire(dossier, f"coupure-{essai}.json", r)
    print(json.dumps(r, ensure_ascii=False), flush=True)
    return 0 if r.get("conforme") else 1


def creer_sonde():
    """Import ROS ici : l'analyse reste testable sans graphe."""
    from clawbot_interfaces.action import ExecuteSkill
    from control_msgs.action import FollowJointTrajectory
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    import rclpy
    from rclpy.action import ActionClient
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Int32MultiArray, String

    class Sonde(Node):
        def __init__(self):
            super().__init__("hil_essais")
            self.odom, self.angles = None, None
            self.recus = {"scan": 0, "odom": 0, "angles": 0}
            self.positions, self.commandes, self.retours = [], [], {}
            self.create_subscription(Odometry, "/odom", self._odom, 20)
            self.create_subscription(Odometry, "/odom_raw", self._brute, 50)
            self.create_subscription(Twist, "/sim/cmd_vel_moteurs", self._moteurs, 50)
            self.create_subscription(Int32MultiArray, "/arm/servo_angles", self._angles, 10)
            self.create_subscription(LaserScan, "/scan", self._scan, qos_profile_sensor_data)
            self.ping = self.create_publisher(String, "/hil/ping", 100)
            self.pong = self.create_publisher(String, "/hil/pong", 100)
            self.skills = ActionClient(self, ExecuteSkill, "/clawbot/execute_skill")
            self.bras = ActionClient(self, FollowJointTrajectory,
                                     "/arm_controller/follow_joint_trajectory")

        def _odom(self, m):
            p, q = m.pose.pose.position, m.pose.pose.orientation
            self.odom = (p.x, p.y, math.atan2(2 * (q.w * q.z + q.x * q.y),
                                              1 - 2 * (q.y * q.y + q.z * q.z)))
            self.recus["odom"] += 1

        def _brute(self, m):
            p = m.pose.pose.position
            self.positions.append((time.time(), p.x, p.y))

        def _moteurs(self, m):
            self.commandes.append((time.time(), math.hypot(m.linear.x, m.linear.y)
                                   + abs(m.angular.z)))

        def _angles(self, m):
            self.angles = (time.monotonic(), list(m.data))
            self.recus["angles"] += 1

        def _scan(self, _m):
            self.recus["scan"] += 1

        def jusqu_a(self, condition, duree_s) -> bool:
            fin = time.monotonic() + duree_s
            while time.monotonic() < fin and not condition():
                rclpy.spin_once(self, timeout_sec=0.02)
            return bool(condition())

        def attendre(self, duree_s):
            self.jusqu_a(lambda: False, duree_s)

        def _action(self, client, but, duree_s):
            if not client.wait_for_server(timeout_sec=30.0):
                return None, "action absente"
            envoi = client.send_goal_async(but)
            if not self.jusqu_a(envoi.done, 15.0) or not envoi.result().accepted:
                return None, "but refusé"
            suivi = envoi.result().get_result_async()
            if not self.jusqu_a(suivi.done, duree_s):
                return None, "sans réponse"
            return suivi.result().result, ""

        def skill(self, nom, params, duree_s=40.0):
            but = ExecuteSkill.Goal(skill=nom, params_json=json.dumps(params), timeout_s=duree_s)
            r, motif = self._action(self.skills, but, duree_s + 15.0)
            return motif or (f"{r.error_code} {r.message}".strip() if r.outcome else "")

        def lancer_sans_attendre(self, nom, params, duree_s):
            but = ExecuteSkill.Goal(skill=nom, params_json=json.dumps(params), timeout_s=duree_s)
            self.skills.wait_for_server(timeout_sec=30.0)
            envoi = self.skills.send_goal_async(but)
            return self.jusqu_a(envoi.done, 15.0) and envoi.result().accepted

        def geste(self, angles):
            from builtin_interfaces.msg import Duration
            from trajectory_msgs.msg import JointTrajectoryPoint
            but = FollowJointTrajectory.Goal()
            but.trajectory.joint_names = [f"arm_joint{i}" for i in range(1, 6)]
            but.trajectory.points = [JointTrajectoryPoint(
                positions=[float(a) for a in angles], time_from_start=Duration(sec=4))]
            r, motif = self._action(self.bras, but, 60.0)
            return motif or (f"{r.error_code} {r.error_string}".strip() if r.error_code else "")

    rclpy.init()
    return Sonde()


def latence(n, dossier) -> int:
    n.jusqu_a(lambda: n.recus["scan"] and n.recus["odom"] and n.recus["angles"], 30.0)
    from std_msgs.msg import String
    n.create_subscription(String, "/hil/pong", lambda m: n.retours.setdefault(
        int(m.data), time.monotonic()), 100)
    n.attendre(3.0)
    n.recus = dict.fromkeys(n.recus, 0)
    departs, debut = {}, time.monotonic()
    while time.monotonic() - debut < 60.0:
        i = len(departs)
        departs[i] = time.monotonic()
        n.ping.publish(String(data=str(i)))
        n.attendre(0.02)
    duree = time.monotonic() - debut
    cadences = {k: round(v / duree, 1) for k, v in n.recus.items()}
    n.attendre(1.0)
    ms = sorted(1000 * (n.retours[i] - t) for i, t in departs.items() if i in n.retours)
    pertes = 1.0 - len(ms) / len(departs)
    r = {"envoyes": len(departs), "pertes_pct": round(100 * pertes, 2),
         "aller_retour_ms": {"mediane": round(ms[len(ms) // 2], 1),
                             "p99": round(ms[int(0.99 * (len(ms) - 1))], 1)} if ms else None,
         "cadences_hz": cadences,
         "conforme": pertes <= 0.01 and cadences["scan"] >= 8.0 and cadences["odom"] >= 8.0}
    ecrire(dossier, "latence.json", r)
    print(json.dumps(r, ensure_ascii=False), flush=True)
    return 0 if r["conforme"] else 1


def trajets(n, dossier) -> int:
    from clawbot_arm_controller.servo_mapping import default_arm_specs
    if not n.jusqu_a(lambda: n.odom and n.angles, 30.0):
        print("odométrie ou angles du bras absents", file=sys.stderr)
        return 1
    lignes = []

    def noter(nom, demande, mesure, tolerance, erreur):
        ecart = abs(mesure - demande)
        lignes.append({"essai": nom, "demande": round(demande, 3), "mesure": round(mesure, 3),
                       "ecart": round(ecart, 3), "erreur": erreur,
                       "conforme": not erreur and ecart <= tolerance})
        print(json.dumps(lignes[-1], ensure_ascii=False), flush=True)

    for i in (1, 2, 3):
        a = n.odom
        erreur = n.skill("move_relative", {"dx_m": 0.3, "max_speed_mps": 0.1})
        n.attendre(1.5)
        noter(f"avance {i}", 0.3, math.dist(a[:2], n.odom[:2]), TOLERANCE_M, erreur)
    for i in (1, 2, 3):
        a = n.odom
        erreur = n.skill("rotate", {"angle_rad": 1.57})
        n.attendre(1.5)
        d = n.odom[2] - a[2]
        noter(f"rotation {i}", 1.57, math.atan2(math.sin(d), math.cos(d)), TOLERANCE_RAD, erreur)
    specs = default_arm_specs()
    for i in (1, 2, 3):
        for nom, q in (("geste", (GESTE_RAD, *TRANSPORT[1:])), ("retour", TRANSPORT)):
            erreur = n.geste(q)
            n.attendre(1.0)
            demande = [s.to_servo_deg(v) for s, v in zip(specs, q)]
            pire = max(range(5), key=lambda k: abs(n.angles[1][k] - demande[k]))
            noter(f"{nom} {i} (servo {pire + 1})", demande[pire], n.angles[1][pire],
                  TOLERANCE_BRAS_DEG, erreur)
    bons = sum(x["conforme"] for x in lignes)
    ecrire(dossier, "trajets.json", {"conformes": bons, "total": len(lignes), "essais": lignes})
    return 0 if bons == len(lignes) else 1


def avance(n, dossier, essai) -> int:
    if not n.jusqu_a(lambda: n.odom, 30.0):
        return 1
    a = n.odom
    if not n.lancer_sans_attendre("move_relative", {"dx_m": 1.0, "max_speed_mps": 0.1}, 60.0):
        print("but refusé", file=sys.stderr)
        return 1
    if not n.jusqu_a(lambda: math.dist(a[:2], n.odom[:2]) > 0.10, 30.0):
        print("la base n'a pas démarré", file=sys.stderr)
        return 1
    Path(dossier, f"parti-{essai}").touch()
    n.attendre(12.0)
    return 0


def releve(n, dossier, essai) -> int:
    """Enregistre jusqu'à 10 s après la coupure signalée par l'hôte (90 s au plus)."""
    coupe = Path(dossier, f"coupe-{essai}.txt")
    n.jusqu_a(coupe.exists, 90.0)
    n.attendre(10.0)
    ecrire(dossier, f"releve-{essai}.json",
           {"positions": n.positions[-3000:], "commandes": n.commandes[-3000:]})
    return 0


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    mode, dossier, *reste = sys.argv[1:]
    if mode == "bilan":
        return bilan(dossier, reste[0])
    n = creer_sonde()
    if mode == "echo":
        from std_msgs.msg import String
        n.create_subscription(String, "/hil/ping", n.pong.publish, 100)
        n.attendre(3600.0)
        return 0
    return {"latence": latence, "trajets": trajets, "avance": avance,
            "releve": releve}[mode](n, dossier, *reste)


if __name__ == "__main__":
    raise SystemExit(main())
