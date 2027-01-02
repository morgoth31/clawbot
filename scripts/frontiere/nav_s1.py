"""nav_s1.py — le skill `navigate_to` par l'action /clawbot/execute_skill, S1 aux commandes.

Dix buts, trois annulations, trois arrêts d'urgence, un but hors de la pièce. La référence est
la pose lue dans GAZEBO (`ign model -m clawbot -p`), comparée au but DEMANDÉ : ni la pose de
TF, ni ce que le skill annonce.

Un échec est classé, jamais rejoué : chaque essai rend son issue, son code et son message.
"""
import argparse
import json
import math
import re
import subprocess
import sys
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool

#: L'arbitre s'abonne en TRANSIENT_LOCAL + RELIABLE : un éditeur VOLATILE ne lui délivre
#: rien (mesure : « incompatible QoS … DURABILITY »). L'arrêt d'urgence doit être lu.
QOS_ESTOP = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                       durability=DurabilityPolicy.TRANSIENT_LOCAL)

ACTION = "/clawbot/execute_skill"
_NOMBRE = r"(-?[\d.]+(?:e-?\d+)?)"

#: Boîte de piece.sdf : centre, angle, demi-côté ; et rayon du robot dans nav2.yaml.
BOITE, RAYON_ROBOT_M = (1.2, 0.8, 0.6, 0.2), 0.22


def distance_boite(x, y):
    """Distance d'un point au bord de la boîte, zéro s'il est dedans."""
    dx, dy, c, s = x - BOITE[0], y - BOITE[1], math.cos(BOITE[2]), math.sin(BOITE[2])
    return math.hypot(max(abs(c * dx + s * dy) - BOITE[3], 0.0),
                      max(abs(c * dy - s * dx) - BOITE[3], 0.0))


#: Buts atteignables (x, y, yaw). Le but 8 valait (1,2 ; 0,5) : à 4,8 cm de la boîte pour un
#: robot de 22 cm de rayon, donc impossible. Nav2 s'arrêtait au point libre le plus proche.
BUTS = [(0.8, 0.0, 0.0), (0.6, -0.9, -1.57), (0.6, 0.9, 1.57), (0.0, 1.0, 1.57),
        (-0.8, 0.0, 3.14), (-0.6, -0.9, -1.57), (0.0, -1.0, -1.57), (1.6, 0.1, 0.5),
        (1.2, -0.5, -0.5), (0.3, 0.3, 0.0)]
#: Trois buts assez loin pour être annulés en route.
ANNULATIONS = [(1.6, 1.2, 0.9), (-1.6, 1.2, 2.2), (1.6, -1.2, -0.9)]
#: Trois buts pour couper l'arrêt d'urgence en plein déplacement.
ARRTETS = [(1.6, 1.2, 0.9), (-1.6, 1.2, 2.2), (1.6, -1.2, -0.9)]
#: Hors de la pièce : 20 m, très au-delà des murs.
HORS_PIECE = (20.0, 0.0, 0.0)


def pose_gazebo():
    """(x, y, yaw) du modèle `clawbot` dans Gazebo, ou None (3 tentatives)."""
    for _ in range(3):
        try:
            sortie = subprocess.run(["ign", "model", "-m", "clawbot", "-p"], capture_output=True,
                                    text=True, timeout=20, check=False).stdout
        except (subprocess.SubprocessError, OSError):
            sortie = ""
        v = re.findall(rf"\[{_NOMBRE} {_NOMBRE} {_NOMBRE}\]", sortie)
        if len(v) >= 2:
            return (float(v[0][0]), float(v[0][1]), float(v[1][2]))
        time.sleep(0.2)
    return None


def ecart(but, pose):
    if pose is None:
        return None, None
    delta = but[2] - pose[2]
    return (round(math.hypot(but[0] - pose[0], but[1] - pose[1]), 3),
            round(abs(math.atan2(math.sin(delta), math.cos(delta))), 3))


class Sonde(Node):
    def __init__(self):
        super().__init__("nav_s1")
        self.client = ActionClient(self, ExecuteSkill, ACTION)
        self.estop = self.create_publisher(Bool, "/safety/estop", QOS_ESTOP)

    def attendre(self, s):
        fin = time.monotonic() + s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)

    def but(self, nom, cible, arret_apres=None, estop_apres=None, timeout_s=120.0):
        """Un but. `arret_apres` annule au bout de N s ; `estop_apres` coupe l'urgence."""
        avant = pose_gazebo()
        objectif = ExecuteSkill.Goal()
        objectif.skill = "navigate_to"
        objectif.params_json = json.dumps({"x": cible[0], "y": cible[1], "yaw": cible[2],
                                           "frame": "map"})
        objectif.timeout_s = timeout_s
        debut = time.monotonic()
        envoi = self.client.send_goal_async(objectif)
        fin = time.monotonic() + 15
        while time.monotonic() < fin and not envoi.done():
            rclpy.spin_once(self, timeout_sec=0.05)
        if not envoi.done() or not envoi.result().accepted:
            return {"nom": nom, "but": list(cible), "accepte": False,
                    "message": "objectif refuse par le serveur", "avant": avant}
        poignee = envoi.result()
        suivi = poignee.get_result_async()
        declenche = None
        while not suivi.done():
            rclpy.spin_once(self, timeout_sec=0.05)
            ecoule = time.monotonic() - debut
            if arret_apres is not None and declenche is None and ecoule >= arret_apres:
                poignee.cancel_goal_async()
                declenche = "annulation a %.1f s" % ecoule
            if estop_apres is not None and declenche is None and ecoule >= estop_apres:
                self.estop.publish(Bool(data=True))
                declenche = "arret d'urgence a %.1f s" % ecoule
        r = suivi.result().result if suivi.done() else None
        apres = pose_gazebo()
        e_m, e_rad = ecart(cible, apres)
        if estop_apres is not None:
            self.estop.publish(Bool(data=False))
        return {"nom": nom, "but": list(cible), "accepte": True,
                "outcome": getattr(r, "outcome", None),
                "code": getattr(r, "error_code", ""),
                "categorie": getattr(r, "error_category", ""),
                "message": getattr(r, "message", ""),
                "declenche": declenche,
                "avant": avant, "apres": apres,
                "ecart_m": e_m, "ecart_rad": e_rad,
                "duree_s": round(time.monotonic() - debut, 1)}


def main():
    parseur = argparse.ArgumentParser(description="Banc navigate_to par S1")
    parseur.add_argument("dossier", help="Dossier de sortie pour nav_s1.json")
    parseur.add_argument("--hors-piece", choices=("debut", "fin"), default="debut",
                         help="Position du but hors pièce (défaut : debut)")
    parseur.add_argument("--max-buts", type=int, default=0,
                         help="Limiter au N premiers buts (0 = tous)")
    parseur.add_argument("--sans-annulations", action="store_true",
                         help="Ne pas jouer les 3 annulations")
    parseur.add_argument("--sans-arrets", action="store_true",
                         help="Ne pas jouer les 3 arrêts d'urgence")
    args = parseur.parse_args()
    dossier = args.dossier
    buts_actifs = BUTS[:args.max_buts] if args.max_buts > 0 else BUTS

    rclpy.init()
    n = Sonde()
    resultat = {"buts": [], "annulations": [], "arrets": [], "hors_piece": None,
                "hors_piece_position": args.hors_piece}
    try:
        if not n.client.wait_for_server(timeout_sec=60.0):
            print("action /clawbot/execute_skill absente", flush=True)
            return 1
        for cible in BUTS + ANNULATIONS + ARRTETS:
            if distance_boite(*cible[:2]) < RAYON_ROBOT_M + 0.10:
                raise SystemExit(f"but impossible dans le banc : {cible}")
        if args.hors_piece == "debut":
            # Avant les arrêts d'urgence : ils restent verrouillés et refuseraient ce but à leur tour.
            resultat["hors_piece"] = n.but("hors piece", HORS_PIECE, timeout_s=40.0)
            print("hors piece -> outcome=%s %s %s" % (
                resultat["hors_piece"].get("outcome"), resultat["hors_piece"].get("code"),
                resultat["hors_piece"].get("message")), flush=True)
        for i, cible in enumerate(buts_actifs, 1):
            e = n.but("but %d" % i, cible)
            resultat["buts"].append(e)
            print("but %d %s -> outcome=%s ecart=%s m %s rad" %
                  (i, cible, e.get("outcome"), e.get("ecart_m"), e.get("ecart_rad")), flush=True)
            n.attendre(2.0)
        if not args.sans_annulations:
            for i, cible in enumerate(ANNULATIONS, 1):
                e = n.but("annulation %d" % i, cible, arret_apres=3.0)
                resultat["annulations"].append(e)
                print("annulation %d -> outcome=%s %s" % (i, e.get("outcome"), e.get("message")),
                      flush=True)
                n.attendre(3.0)
        if args.hors_piece == "fin":
            resultat["hors_piece"] = n.but("hors piece", HORS_PIECE, timeout_s=40.0)
            print("hors piece -> outcome=%s %s %s" % (
                resultat["hors_piece"].get("outcome"), resultat["hors_piece"].get("code"),
                resultat["hors_piece"].get("message")), flush=True)
        if not args.sans_arrets:
            for i, cible in enumerate(ARRTETS, 1):
                e = n.but("arret %d" % i, cible, estop_apres=3.0)
                resultat["arrets"].append(e)
                print("arret %d -> outcome=%s %s" % (i, e.get("outcome"), e.get("message")),
                      flush=True)
                n.attendre(4.0)
    finally:
        with open("%s/nav_s1.json" % dossier, "w", encoding="utf-8") as f:
            json.dump(resultat, f, indent=1, ensure_ascii=False)
        n.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
