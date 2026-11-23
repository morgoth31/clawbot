#!/usr/bin/env python3
"""Extrait d'un bag les données nécessaires aux mesures hors robot.

Sortie (dans le dossier --out) :
  scan.npz    stamps[N], ranges[N,n_pts] (float32, NaN = portée invalide),
              scan_time[N], time_increment[N], angle_min, angle_increment
  poses.csv   t,x,y,lacet,wz   (depuis /odom : pose de l'EKF enregistrée sur le robot)
  imu.csv     t,wz             (depuis /imu/data_raw, forme fine du lacet)
  meta.json   comptages et provenance

Le bag est lu par `rosbag2_py` en mémoire, sans graphe DDS ni nœud : la mesure est
déterministe et ne dépend d'aucun ordonnancement.

Piège connu : un dossier de bag qui contient à la fois le `.db3` et le `.db3.zstd`, avec
`compression_format: zstd` dans `metadata.yaml`, fait ouvrir l'archive au lieu de la base.
Utilisez un dossier dont le `metadata.yaml` ne référence que le `.db3` (option --bag).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np
import rosbag2_py
from nav_msgs.msg import Odometry
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import Imu, LaserScan


def _lacet(q) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bag", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    sortie = Path(args.out)
    sortie.mkdir(parents=True, exist_ok=True)

    lecteur = rosbag2_py.SequentialReader()
    lecteur.open(rosbag2_py.StorageOptions(uri=args.bag, storage_id="sqlite3"),
                 rosbag2_py.ConverterOptions("cdr", "cdr"))

    stamps, ranges, scan_time, time_inc = [], [], [], []
    angle_min = angle_inc = None
    poses, imu = [], []
    n_msg = {"scan": 0, "odom": 0, "imu": 0}

    while lecteur.has_next():
        sujet, donnees, _t = lecteur.read_next()
        if sujet == "/scan":
            m = deserialize_message(donnees, LaserScan)
            if angle_inc is not None and abs(m.angle_increment - angle_inc) > 1e-9:
                print("REFUS : angle_increment variable d'un scan à l'autre", file=sys.stderr)
                return 2
            angle_min = m.angle_min
            angle_inc = m.angle_increment
            brut = np.asarray(m.ranges, dtype=np.float32)
            brut[(brut < m.range_min) | (brut > m.range_max) | ~np.isfinite(brut)] = np.nan
            ranges.append(brut)
            stamps.append(m.header.stamp.sec + m.header.stamp.nanosec * 1e-9)
            scan_time.append(m.scan_time)
            time_inc.append(m.time_increment)
            n_msg["scan"] += 1
        elif sujet == "/odom":
            m = deserialize_message(donnees, Odometry)
            poses.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9,
                          m.pose.pose.position.x, m.pose.pose.position.y,
                          _lacet(m.pose.pose.orientation), m.twist.twist.angular.z))
            n_msg["odom"] += 1
        elif sujet == "/imu/data_raw":
            m = deserialize_message(donnees, Imu)
            imu.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9,
                        m.angular_velocity.z))
            n_msg["imu"] += 1

    if not ranges:
        print("REFUS : aucun /scan dans le bag", file=sys.stderr)
        return 2
    np.savez_compressed(sortie / "scan.npz",
                        stamps=np.asarray(stamps, dtype=np.float64),
                        ranges=np.vstack(ranges),
                        scan_time=np.asarray(scan_time, dtype=np.float64),
                        time_increment=np.asarray(time_inc, dtype=np.float64),
                        angle_min=np.float64(angle_min),
                        angle_increment=np.float64(angle_inc))
    with (sortie / "poses.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "x", "y", "lacet", "wz"])
        w.writerows(poses)
    with (sortie / "imu.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "wz"])
        w.writerows(imu)

    (sortie / "meta.json").write_text(json.dumps({
        "bag": str(Path(args.bag).resolve()),
        "messages": n_msg,
        "n_scans": len(stamps),
        "n_points": int(ranges[0].size),
        "angle_min": float(angle_min),
        "angle_increment": float(angle_inc),
        "scan_time_median": float(np.median(scan_time)),
        "time_increment_median": float(np.median(time_inc)),
        "t_premier": float(min(stamps)),
        "t_dernier": float(max(stamps)),
        "duree": float(max(stamps) - min(stamps)),
    }, indent=1, sort_keys=True), encoding="utf-8")
    print(json.dumps({"scans": len(stamps), "points": int(ranges[0].size),
                      "odom": n_msg["odom"], "imu": n_msg["imu"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
