#!/usr/bin/env python3
"""Sonde de mouvement : fréquences, facteur temps réel, éditeurs, arrêt final.

La fenêtre de mouvement va de la première à la dernière consigne /cmd_vel_safe non nulle.
Les fonctions de calcul sont pures ; ROS n'est importé que dans main().
"""
import argparse
import json
import signal
import sys
import time

SEUIL_NUL = 1e-3


def frequence(instants):
    """Fréquence moyenne (Hz), ou None sous deux échantillons."""
    if len(instants) < 2 or instants[-1] <= instants[0]:
        return None
    return round((len(instants) - 1) / (instants[-1] - instants[0]), 3)


def plus_grand_trou(instants):
    return round(max(b - a for a, b in zip(instants, instants[1:])), 3) \
        if len(instants) > 1 else None


def fenetre_mouvement(cmds):
    actifs = [t for t, actif in cmds if actif]
    return (actifs[0], actifs[-1]) if actifs else None


def regrouper(valeurs):
    sortie = []
    for v in valeurs:
        if sortie and sortie[-1][0] == v:
            sortie[-1][1] += 1
        else:
            sortie.append([v, 1])
    return sortie


def synthese(scan, odom, horloge, cmds, editeurs, statuts, etats):
    """Une fenêtre absente donne des valeurs None : l'essai sera INDETERMINE, jamais vert."""
    f = fenetre_mouvement(cmds)
    def dedans(instants):
        return [t for t in instants if f and f[0] <= t <= f[1]]
    h = [(t, s) for t, s in horloge if f and f[0] <= t <= f[1]]
    rtf = None
    if len(h) > 1 and h[-1][0] > h[0][0]:
        rtf = round((h[-1][1] - h[0][1]) / (h[-1][0] - h[0][0]), 3)
    n = [c for t, c in editeurs if f and f[0] <= t <= f[1]]
    return {
        'duree_mouvement_s': round(f[1] - f[0], 3) if f else None,
        'scan_hz': frequence(dedans(scan)), 'scan_trou_max_s': plus_grand_trou(dedans(scan)),
        'odom_hz': frequence(dedans(odom)), 'rtf': rtf,
        'editeurs_min': min(n) if n else None, 'editeurs_max': max(n) if n else None,
        'consigne_finale_nulle': (not cmds[-1][1]) if f else None,
        'reflexe': regrouper(statuts), 'securite': regrouper(etats),
    }


def main():
    import rclpy
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
    from rclpy.signals import SignalHandlerOptions
    from rosgraph_msgs.msg import Clock
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import String

    p = argparse.ArgumentParser()
    p.add_argument('--sortie', required=True)
    p.add_argument('--duree', type=float, default=300.0)
    a = p.parse_args()
    stop = []
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    n = Node('mesure_mouvement')
    scan, odom, horloge, cmds, editeurs, statuts, etats = [], [], [], [], [], [], []
    t = time.monotonic

    def champ(msg, cle):
        try:
            return json.loads(msg.data).get(cle)
        except (ValueError, AttributeError):
            return msg.data[:80]

    # /clock sort à plusieurs centaines de Hz : profondeur 1, pour ne pas retarder /scan.
    rapide = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
    n.create_subscription(Clock, '/clock', lambda m: horloge.append(
        (t(), m.clock.sec + m.clock.nanosec * 1e-9)), rapide)
    n.create_subscription(LaserScan, '/scan', lambda m: scan.append(t()), qos_profile_sensor_data)
    n.create_subscription(Odometry, '/odom', lambda m: odom.append(t()), 50)
    n.create_subscription(Twist, '/cmd_vel_safe', lambda m: cmds.append((t(), any(
        abs(v) > SEUIL_NUL for v in (m.linear.x, m.linear.y, m.angular.z)))), 50)
    n.create_subscription(String, '/s1/reflex/decision',
                          lambda m: statuts.append(champ(m, 'status')), 20)
    n.create_subscription(String, '/safety/state', lambda m: etats.append(champ(m, 'state')), 20)
    fin, prochain = t() + a.duree, 0.0
    while not stop and t() < fin:
        rclpy.spin_once(n, timeout_sec=0.05)
        if t() >= prochain:
            editeurs.append((t(), n.count_publishers('/cmd_vel_safe')))
            prochain = t() + 0.25
    with open(a.sortie, 'w', encoding='utf-8') as f:
        json.dump(synthese(scan, odom, horloge, cmds, editeurs, statuts, etats), f,
                  ensure_ascii=False, indent=2)
    n.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == '__main__':
    sys.exit(main())
