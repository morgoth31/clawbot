#!/usr/bin/env python3
"""Vérifie le réflexe sur le robot réel, robot sur cales.

Le réflexe doit être lancé en mode actif et être seul éditeur de `/cmd_vel_safe` (l'arbitre
legacy arrêté). L'essai demande une dérogation, publie une consigne, et mesure :

  - ce que le réflexe publie sur `/cmd_vel_safe` (il doit publier la consigne dérogée) ;
  - ce que l'odométrie fait (le robot est sur cales : les roues tournent, `/odom` avance) ;
  - ce que le réflexe décide quand la dérogation est levée (retour à zéro).

Aucune roue ne touche le sol : le déplacement réel est nul, seule l'odométrie bouge.

Usage : python3 scripts/verifier_reflexe_reel.py [--vitesse 0.10] [--duree 3.0]
Provenance : jetson@192.168.1.47, ROS_DOMAIN_ID=28.
"""

import argparse
import json
import math
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from std_msgs.msg import Bool, String


class VerifReflexe(Node):
    def __init__(self):
        super().__init__("verif_reflexe_reel")
        self.pub_consigne = self.create_publisher(Twist, "/cmd_vel/teleop", 10)
        self.pub_deadman = self.create_publisher(Bool, "/teleop/deadman", 10)
        self.pub_derogation = self.create_publisher(String, "/safety/derogation", 10)
        self.safe = []
        self.decision = None
        self.x = None
        self.y = None
        self.yaw = None
        self.create_subscription(Twist, "/cmd_vel_safe", lambda m: self.safe.append(m.linear.x), 20)
        self.create_subscription(String, "/s1/reflex/decision", self._sur_decision, 10)
        self.create_subscription(Odometry, "/odom", self._sur_odom, 20)

    def _sur_decision(self, m):
        try:
            self.decision = json.loads(m.data)
        except json.JSONDecodeError:
            pass

    def _sur_odom(self, m):
        self.x = m.pose.pose.position.x
        self.y = m.pose.pose.position.y
        q = m.pose.pose.orientation
        # Lacet en convention ENU : c'est lui qui décide ce que `position.x` mesure vraiment.
        self.yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                              1.0 - 2.0 * (q.y * q.y + q.z * q.z))

    def pose(self):
        return (self.x, self.y, self.yaw)

    def tourne(self, duree, vitesse=None, derogation=None):
        fin = time.time() + duree
        prochain = 0.0
        while time.time() < fin:
            t = time.time()
            self.pub_deadman.publish(Bool(data=True))
            if vitesse is not None and t >= prochain:
                m = Twist()
                m.linear.x = vitesse
                self.pub_consigne.publish(m)
                self.pub_deadman.publish(Bool(data=True))
                prochain = t + 0.05
            if derogation is not None:
                self.pub_derogation.publish(derogation)
            rclpy.spin_once(self, timeout_sec=0.01)

    def deroguer(self, actif, motif="verification du reflexe reel", duree_s=60.0):
        m = String()
        m.data = json.dumps({"actif": actif, "motif": motif,
                             "emetteur": "hermes", "duree_s": duree_s})
        self.tourne(0.6, derogation=m)


def main(argv=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--vitesse", type=float, default=0.10)
    analyseur.add_argument("--duree", type=float, default=3.0)
    args = analyseur.parse_args(argv)

    rclpy.init()
    n = VerifReflexe()
    resultats = []
    try:
        n.tourne(4.0)
        if n.decision is None:
            print("ECHEC : le reflexe ne publie pas sur /s1/reflex/decision")
            return 1

        editeurs = n.count_publishers("/cmd_vel_safe")
        resultats.append(("0. reflexe seul editeur de /cmd_vel_safe", editeurs == 1,
                          f"editeurs={editeurs}"))
        print(f"decision initiale : {n.decision}")
        x0 = n.x
        pose0 = n.pose()

        # Dérogation, puis consigne.
        n.deroguer(True)
        n.safe.clear()
        n.tourne(args.duree, vitesse=args.vitesse)
        publiees = [v for v in n.safe if abs(v) > 1e-6]
        moyenne = sum(publiees) / len(publiees) if publiees else 0.0
        resultats.append(("1. derogation : le reflexe publie la consigne",
                          bool(publiees) and abs(moyenne - args.vitesse) < 0.02,
                          f"echantillons={len(publiees)} moyenne={moyenne:.3f} m/s"))
        n.tourne(1.5)
        x1 = n.x
        pose1 = n.pose()
        avance = (x1 - x0) if (x0 is not None and x1 is not None) else None
        resultats.append(("2. odometrie : deplacement positif de la consigne",
                          avance is not None and avance > 0.01,
                          f"x {x0:.4f} -> {x1:.4f} (delta {avance if avance is None else round(avance, 4)} m)"))

        # Distance parcourue et projection attendue : sans le lacet, un déplacement en ligne droite
        # peut sembler trop court alors qu'il se projette simplement sur un autre axe. C'est le point
        # qui manquait pour trancher le « facteur 2,04 » (voir docs/CAMPAGNE_CALIBRATION.md).
        if None not in (*pose0, *pose1):
            dx = pose1[0] - pose0[0]
            dy = pose1[1] - pose0[1]
            distance = math.hypot(dx, dy)
            cap = math.atan2(math.sin(pose0[2]), math.cos(pose0[2]))
            projection = distance * math.cos(cap)
            commande = args.vitesse * args.duree
            print(f"\npose avant : x={pose0[0]:+.4f} y={pose0[1]:+.4f} lacet={math.degrees(pose0[2]):+.1f}°")
            print(f"pose apres : x={pose1[0]:+.4f} y={pose1[1]:+.4f} lacet={math.degrees(pose1[2]):+.1f}°")
            print(f"dx={dx:+.4f} dy={dy:+.4f} distance={distance:.4f} m  (consigne {commande:.3f} m)")
            print(f"projection attendue sur x = distance*cos({math.degrees(cap):+.1f}°) = {projection:.4f} m")
            print(f"rapport distance/consigne = {distance / commande * 100 if commande else float('nan'):.1f} %"
                  f"   rapport x/consigne = {dx / commande * 100 if commande else float('nan'):.1f} %\n")

        # Levée : le réflexe doit repasser à zéro.
        n.deroguer(False)
        n.safe.clear()
        n.tourne(1.5, vitesse=args.vitesse)
        publiees = [v for v in n.safe if abs(v) > 1e-6]
        resultats.append(("3. derogation levee : plus aucune consigne transmise",
                          not publiees,
                          f"echantillons non nuls={len(publiees)}"))

        print()
        for nom, ok, detail in resultats:
            print(f"{'OK  ' if ok else 'ECHEC'} {nom} ({detail})")
        echecs = sum(1 for _, ok, _ in resultats if not ok)
        print(f"\n{len(resultats) - echecs}/{len(resultats)} verifications OK")
        return 0 if echecs == 0 else 2
    finally:
        z = Twist()
        for _ in range(10):
            n.pub_consigne.publish(z)
            n.tourne(0.05)
        n.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
