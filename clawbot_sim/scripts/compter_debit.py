"""Compte les messages réellement reçus sur quelques topics, sur une fenêtre donnée.

    python3 compter_debit.py 10 /odom /scan /clock

`ros2 topic hz` dépend d'un démon qui, dans un conteneur chargé, s'abonne tard et rend une
moyenne fausse. Un abonné rclpy qui compte les messages sur une fenêtre fixe ne dépend de
rien d'autre que du graphe.
"""
from __future__ import annotations

import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data


def main(argv: list[str]) -> int:
    duree = float(argv[1]) if len(argv) > 1 else 10.0
    topics = argv[2:] or ["/clock", "/odom", "/scan", "/joint_states"]
    rclpy.init()
    noeud = Node("compteur_debit")
    compteurs = {t: 0 for t in topics}
    for topic in topics:
        # Les capteurs publient en BEST_EFFORT : un abonné par défaut ne reçoit rien.
        noeud.create_subscription(
            __import__("rclpy").__dict__.get("type_support", None) or object,
            topic, lambda m, t=topic: compteurs.__setitem__(t, compteurs[t] + 1),
            qos_profile_sensor_data) if False else None
    # Type générique : on s'abonne sans type en utilisant des abonnements par type connu.
    from sensor_msgs.msg import Image, Imu, JointState, LaserScan
    from nav_msgs.msg import Odometry
    from rosgraph_msgs.msg import Clock
    types = {"/clock": Clock, "/odom": Odometry, "/scan": LaserScan,
             "/joint_states": JointState, "/imu/data_raw": Imu,
             "/camera/color/image_raw": Image, "/camera/depth/image_raw": Image,
             "/wrist_camera/image_raw": Image}
    for topic in topics:
        classe = types.get(topic)
        if classe is None:
            print(f"{topic}: type inconnu, ignoré")
            continue
        noeud.create_subscription(
            classe, topic, lambda m, t=topic: compteurs.__setitem__(t, compteurs[t] + 1),
            qos_profile_sensor_data)

    fin = time.time() + duree
    while time.time() < fin:
        rclpy.spin_once(noeud, timeout_sec=0.1)
    for topic in topics:
        if topic in types:
            print(f"{topic:30s} {compteurs[topic] / duree:6.2f} Hz  ({compteurs[topic]} messages)")
    noeud.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
