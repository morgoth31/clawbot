#!/usr/bin/env python3
"""Fabrique un bag « odométrie substituée » pour rejouer le SLAM hors robot.

Le bag de référence porte déjà /odom (sortie de l'EKF au moment de l'enregistrement) et /odom_raw
(roues). Pour comparer deux sources de lacet sans toucher au robot, on reconstruit la trajectoire
et on écrit un bag neuf contenant /scan, /tf_static et la TF `odom -> base_footprint` de la
variante, à la cadence des scans.

    outils/odometrie_offline.py --bag <source> --sortie <bag_dest> --variante ekf|roues|imu

  ekf     la trajectoire enregistrée (référence : ce que le robot a réellement utilisé)
  roues   intégration du twist de /odom_raw (vx, wz) — lacet des roues seul
  imu     translation des roues, lacet de l'IMU (wz corrigé du signe, filtré)

Le but est de répondre à une seule question : **quelle source de lacet donne la carte la plus
propre à scans identiques ?** Le SLAM est ensuite rejoué sur ces bags par `banc_sync.sh`.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import rosbag2_py
from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
from rclpy.serialization import deserialize_message, serialize_message
from sensor_msgs.msg import Imu, LaserScan
from tf2_msgs.msg import TFMessage


def lire(chemin: str):
    lecteur = rosbag2_py.SequentialReader()
    lecteur.open(rosbag2_py.StorageOptions(uri=chemin, storage_id="sqlite3"),
                 rosbag2_py.ConverterOptions("cdr", "cdr"))
    scan, ekf, roues, imu, statique, types = [], [], [], [], [], {}
    while lecteur.has_next():
        sujet, d, t = lecteur.read_next()
        ts = t * 1e-9
        if sujet == "/scan":
            m = deserialize_message(d, LaserScan)
            scan.append((ts, m))
            types["/scan"] = "sensor_msgs/msg/LaserScan"
        elif sujet == "/odom":
            m = deserialize_message(d, Odometry)
            ekf.append((ts, m.pose.pose.position.x, m.pose.pose.position.y,
                        math.atan2(2 * (m.pose.pose.orientation.w * m.pose.pose.orientation.z),
                                   1 - 2 * m.pose.pose.orientation.z ** 2)))
        elif sujet == "/odom_raw":
            m = deserialize_message(d, Odometry)
            roues.append((ts, m.twist.twist.linear.x, m.twist.twist.angular.z))
        elif sujet == "/imu/data_raw":
            m = deserialize_message(d, Imu)
            imu.append((ts, m.angular_velocity.z))
        elif sujet == "/tf_static":
            m = deserialize_message(d, TFMessage)
            statique.append((ts, m))
            types["/tf_static"] = "tf2_msgs/msg/TFMessage"
    return scan, ekf, roues, imu, statique, types


def integrer(serie, t_vise, yaw_depuis=None, filtre=0):
    """Intègre (vx, wz) jusqu'aux instants t_vise, en repartant de zéro au premier point."""
    t = np.array([s[0] for s in serie])
    vx = np.array([s[1] for s in serie])
    wz = np.array([s[2] for s in serie])
    if yaw_depuis is not None:
        yt = np.array([s[0] for s in yaw_depuis])
        yv = np.array([s[1] for s in yaw_depuis])
        wz = np.interp(t, yt, yv)              # lacet imposé par une autre source
    if filtre > 1:
        k = np.ones(filtre) / filtre
        wz = np.convolve(wz, k, mode="same")
    t0 = t_vise[0]
    idx = np.clip(np.searchsorted(t, t_vise), 0, len(t) - 1)
    x = y = lacet = 0.0
    sortie = []
    for k, tt in enumerate(t_vise):
        j = int(idx[k])
        dt = (tt - t[max(0, j - 1)]) if k else 0.0
        dt = max(0.0, min(0.2, dt))
        lacet += wz[j] * dt
        x += vx[j] * math.cos(lacet) * dt
        y += vx[j] * math.sin(lacet) * dt
        sortie.append((x, y, lacet))
    return sortie


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bag", required=True)
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--variante", choices=("ekf", "roues", "imu"), required=True)
    ap.add_argument("--filtre", type=int, default=5, help="lissage du lacet IMU (échantillons)")
    ap.add_argument("--fin", type=float, default=None,
                    help="n'écrire que les scans dont l'horodatage est <= cette valeur")
    args = ap.parse_args()

    scan, ekf, roues, imu, statique, types = lire(args.bag)
    if not scan:
        print("REFUS : aucun /scan", file=sys.stderr)
        return 2
    if args.fin is not None:
        scan = [s for s in scan if s[1].header.stamp.sec + s[1].header.stamp.nanosec * 1e-9
                <= args.fin]
        if len(scan) < 10:
            print("REFUS : moins de 10 scans avant --fin", file=sys.stderr)
            return 2
    t_scan = np.array([s[0] for s in scan])
    t0 = t_scan[0]

    if args.variante == "ekf":
        te = np.array([e[0] for e in ekf])
        xs = [e[1] for e in ekf]
        ys = [e[2] for e in ekf]
        ls = np.unwrap([e[3] for e in ekf])
        pose = [(float(np.interp(t, te, xs)) - float(np.interp(t0, te, xs)),
                 float(np.interp(t, te, ys)) - float(np.interp(t0, te, ys)),
                 float(np.interp(t, te, ls)) - float(np.interp(t0, te, ls))) for t in t_scan]
    elif args.variante == "roues":
        pose = integrer(roues, t_scan)
    else:
        # IMU : le wz brut est de signe opposé au lacet du robot (TF imu_link retournée)
        imu_inv = [(t, -w) for t, w in imu]
        pose = integrer(roues, t_scan, yaw_depuis=imu_inv, filtre=args.filtre)

    if Path(args.sortie).exists():
        print("REFUS : %s existe déjà" % args.sortie, file=sys.stderr)
        return 2
    Path(args.sortie).parent.mkdir(parents=True, exist_ok=True)
    ecrivain = rosbag2_py.SequentialWriter()
    ecrivain.open(rosbag2_py.StorageOptions(uri=args.sortie, storage_id="sqlite3"),
                  rosbag2_py.ConverterOptions("cdr", "cdr"))
    ecrivain.create_topic(rosbag2_py.TopicMetadata(name="/scan", type="sensor_msgs/msg/LaserScan",
                                                   serialization_format="cdr"))
    # /tf_static DOIT être annoncé en TRANSIENT_LOCAL : le TF listener l'écoute dans cette
    # durabilité et refuse un éditeur volatil (« incompatible QoS ... DURABILITY_QOS_POLICY »).
    # Sans cela, base_link->laser_link n'existe pas et 100 % des scans sont jetés.
    qos_static = ("- history: 3\n  depth: 1\n  reliability: 1\n  durability: 1\n"
                  "  deadline:\n    sec: 9223372036\n    nsec: 854775807\n"
                  "  lifespan:\n    sec: 9223372036\n    nsec: 854775807\n"
                  "  liveliness: 1\n  liveliness_lease_duration:\n    sec: 9223372036\n"
                  "    nsec: 854775807\n  avoid_ros_namespace_conventions: false")
    ecrivain.create_topic(rosbag2_py.TopicMetadata(name="/tf_static",
                                                   type="tf2_msgs/msg/TFMessage",
                                                   serialization_format="cdr",
                                                   offered_qos_profiles=qos_static))
    ecrivain.create_topic(rosbag2_py.TopicMetadata(name="/tf", type="tf2_msgs/msg/TFMessage",
                                                   serialization_format="cdr"))
    for ts, m in statique:
        ecrivain.write("/tf_static", serialize_message(m), int(ts * 1e9))

    # TF odom -> base_footprint, horodatée à l'instant du SCAN (header), et non à l'heure de
    # stockage : le scan est publié ~100 ms après son horodatage (fin de tour du lidar), et une
    # TF datée du stockage n'existe pas encore à l'instant que le SLAM demande -> rejet total.
    for k in range(len(scan)):
        ts, m = scan[k]
        t_scan = m.header.stamp.sec + m.header.stamp.nanosec * 1e-9
        ecrivain.write("/scan", serialize_message(m), int(ts * 1e9))
        x, y, lacet = pose[k]
        tr = TransformStamped()
        tr.header.stamp.sec = int(t_scan)
        tr.header.stamp.nanosec = int(round((t_scan - int(t_scan)) * 1e9))
        if tr.header.stamp.nanosec >= 1_000_000_000:
            tr.header.stamp.sec += 1
            tr.header.stamp.nanosec -= 1_000_000_000
        tr.header.frame_id = "odom"
        tr.child_frame_id = "base_footprint"
        tr.transform.translation.x = x
        tr.transform.translation.y = y
        tr.transform.rotation.z = math.sin(lacet / 2.0)
        tr.transform.rotation.w = math.cos(lacet / 2.0)
        ecrivain.write("/tf", serialize_message(TFMessage(transforms=[tr])), int(t_scan * 1e9) - 1)

    del ecrivain
    print("bag écrit : %s (%s, %d scans, lacet final %.2f rad)"
          % (args.sortie, args.variante, len(scan), pose[-1][2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
