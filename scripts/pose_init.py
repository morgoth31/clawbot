#!/usr/bin/env python3
"""Remise à zéro de la pose odométrique du robot.

Le repère `odom` du robot conserve le lacet qu'avait la base au moment où le filtre
`ekf_filter_node` a démarré : une consigne de marche avant vers +x dans le repère base y fait
alors *décroître* x dans `odom`, et les distances mesurées sortent négatives. Sur cales, la
campagne de calibration du 2026-12-31 a mesuré exactement ce cas (−47,5 % à −50,6 % sur quatre
consignes, la vitesse `twist` restant du bon signe).

Ce nœud publie sur `/set_pose` (`geometry_msgs/PoseWithCovarianceStamped`), le topic que
`robot_localization` écoute pour réinitialiser son état. Il relit `/odom` avant et après pour
que le résultat soit vérifié, pas supposé.

Usage :
    python3 scripts/pose_init.py                 # remet x=y=0, lacet=0
    python3 scripts/pose_init.py --lacet-deg 0 --attente 10
    python3 scripts/pose_init.py --verifier-seulement   # ne publie rien, affiche la pose

Provenance : jetson@192.168.1.47, ROS_DOMAIN_ID=28 ; /set_pose a un abonné (/ekf_filter_node),
world_frame = odom, odom_frame = odom (relevé le 2026-12-31).
"""

import argparse
import json
import math
import sys
import time

# Covariances diagonales : une remise à zéro est une décision d'opérateur, pas une mesure. On la
# déclare franche (1 cm, 1°) pour que le filtre la suive plutôt que de la moyenner avec son
# historique.
COVARIANCE_POSITION = 1e-4
COVARIANCE_LACET = (1.0 * math.pi / 180.0) ** 2


def quaternion_depuis_lacet(lacet_rad):
    """Quaternion (x, y, z, w) d'une rotation pure autour de l'axe z."""
    return (0.0, 0.0, math.sin(lacet_rad / 2.0), math.cos(lacet_rad / 2.0))


def lacet_depuis_quaternion(x, y, z, w):
    """Lacet (rad) d'un quaternion, ramené dans ]-pi, pi]."""
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def construire_pose(x_m, y_m, lacet_rad, cadre="odom"):
    """Pose complète, champs nommés et covariance 6x6 diagonale."""
    qx, qy, qz, qw = quaternion_depuis_lacet(lacet_rad)
    diagonale = [COVARIANCE_POSITION, COVARIANCE_POSITION, COVARIANCE_POSITION,
                 COVARIANCE_LACET, COVARIANCE_LACET, COVARIANCE_LACET]
    covariance = [0.0] * 36
    for i, valeur in enumerate(diagonale):
        covariance[i * 6 + i] = valeur
    return {
        "cadre": cadre,
        "x": float(x_m),
        "y": float(y_m),
        "z": 0.0,
        "qx": qx,
        "qy": qy,
        "qz": qz,
        "qw": qw,
        "lacet_rad": float(lacet_rad),
        "covariance": covariance,
    }


def ecart_lacet_rad(a, b):
    """Écart angulaire ramené dans ]-pi, pi] : 179° et −179° sont à 2°, pas à 358°."""
    ecart = (a - b + math.pi) % (2.0 * math.pi) - math.pi
    # Le modulo rend -pi au lieu de +pi pour un demi-tour exact : les deux désignent la même
    # direction, mais une seule est dans l'intervalle annoncé.
    if ecart <= -math.pi:
        ecart += 2.0 * math.pi
    return ecart


def main(argv=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--x", type=float, default=0.0, help="position x cible en mètres")
    analyseur.add_argument("--y", type=float, default=0.0, help="position y cible en mètres")
    analyseur.add_argument("--lacet-deg", type=float, default=0.0,
                           help="lacet cible en degrés (0 = la base regarde +x)")
    analyseur.add_argument("--cadre", default="odom", help="repère de la pose publiée")
    analyseur.add_argument("--repete", type=int, default=5,
                           help="nombre de publications (l'appairage DDS n'est pas instantané)")
    analyseur.add_argument("--attente", type=float, default=8.0,
                           help="secondes d'attente d'un message /odom et d'un abonné /set_pose")
    analyseur.add_argument("--verifier-seulement", action="store_true",
                           help="n'envoie aucune pose, affiche seulement l'état")
    args = analyseur.parse_args(argv)

    import rclpy
    from geometry_msgs.msg import PoseWithCovarianceStamped
    from nav_msgs.msg import Odometry
    from rclpy.node import Node

    class PoseInit(Node):
        def __init__(self):
            super().__init__("pose_init")
            self.pub = self.create_publisher(PoseWithCovarianceStamped, "/set_pose", 10)
            self.pose = None
            self.create_subscription(Odometry, "/odom", self.sur_odom, 20)

        def sur_odom(self, msg):
            p = msg.pose.pose
            self.pose = (p.position.x, p.position.y,
                         lacet_depuis_quaternion(p.orientation.x, p.orientation.y,
                                                 p.orientation.z, p.orientation.w))

        def tourne(self, duree):
            fin = time.time() + duree
            while time.time() < fin:
                rclpy.spin_once(self, timeout_sec=0.02)

    rclpy.init()
    noeud = PoseInit()
    try:
        limite = time.time() + args.attente
        while time.time() < limite:
            noeud.tourne(0.1)
            if noeud.pose is not None and noeud.count_subscribers("/set_pose") > 0:
                break
        if noeud.pose is None:
            print("ECHEC : aucun message sur /odom")
            return 1

        avant = noeud.pose
        print(f"avant : x={avant[0]:+.4f} m, y={avant[1]:+.4f} m, "
              f"lacet={math.degrees(avant[2]):+.1f} degres")

        if args.verifier_seulement:
            print(json.dumps({"pose_avant": {"x": avant[0], "y": avant[1],
                                             "lacet_deg": math.degrees(avant[2])}}))
            return 0

        if noeud.count_subscribers("/set_pose") == 0:
            print("ECHEC : personne n'ecoute /set_pose (le filtre EKF n'est pas lance)")
            return 1

        pose = construire_pose(args.x, args.y, math.radians(args.lacet_deg), args.cadre)
        message = PoseWithCovarianceStamped()
        message.header.frame_id = pose["cadre"]
        message.pose.pose.position.x = pose["x"]
        message.pose.pose.position.y = pose["y"]
        message.pose.pose.position.z = pose["z"]
        message.pose.pose.orientation.x = pose["qx"]
        message.pose.pose.orientation.y = pose["qy"]
        message.pose.pose.orientation.z = pose["qz"]
        message.pose.pose.orientation.w = pose["qw"]
        message.pose.covariance = pose["covariance"]

        for _ in range(max(1, args.repete)):
            message.header.stamp = noeud.get_clock().now().to_msg()
            noeud.pub.publish(message)
            noeud.tourne(0.2)

        noeud.tourne(1.5)
        apres = noeud.pose
        ecart = math.degrees(ecart_lacet_rad(apres[2], math.radians(args.lacet_deg)))
        verdict = abs(ecart) <= 5.0 and abs(apres[0] - args.x) <= 0.05
        print(f"apres : x={apres[0]:+.4f} m, y={apres[1]:+.4f} m, "
              f"lacet={math.degrees(apres[2]):+.1f} degres -> ecart {ecart:+.1f} degres, "
              f"verdict {'OK' if verdict else 'ECHEC'}")
        print(json.dumps({"verdict": "OK" if verdict else "ECHEC",
                          "pose_avant": {"x": avant[0], "y": avant[1],
                                         "lacet_deg": math.degrees(avant[2])},
                          "pose_apres": {"x": apres[0], "y": apres[1],
                                         "lacet_deg": math.degrees(apres[2])},
                          "ecart_deg": ecart}, ensure_ascii=False))
        return 0 if verdict else 2
    finally:
        noeud.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
