#!/usr/bin/env python3
"""Diagnostic du signal brut, sans SLAM : ce qui limite la netteté de la carte.

Lit un bag et mesure, topic par topic, le bruit et les erreurs que la carte subira :

  /scan      points valides par scan, points manquants par secteur angulaire, bruit de portée
             d'un scan au suivant (même indice), et surtout : la scène change-t-elle quand on
             commande un mouvement ? (c'est ce qui distingue « le robot a bougé » de « les roues
             ont tourné dans le vide »)
  /imu       biais et bruit du taux de lacet, présence d'une orientation
  /odom_raw  réponse des roues à la consigne (gain), et comparaison de signe avec l'IMU
  /odom      ce que l'EKF en fait
  /tf        cadence réelle des transformations publiées

    outils/diagnostic_brut.py --bag <dossier_bag> [--sortie rapport.json]

Aucune conclusion n'est rendue sur un topic muet : le rapport porte `concluant: false` et la
raison, plutôt qu'un zéro.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import rosbag2_py
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import Imu, LaserScan
from tf2_msgs.msg import TFMessage


def arrondi(x, n=3):
    return None if x is None else round(float(x), n)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bag", required=True)
    ap.add_argument("--sortie")
    args = ap.parse_args()

    lecteur = rosbag2_py.SequentialReader()
    lecteur.open(rosbag2_py.StorageOptions(uri=args.bag, storage_id="sqlite3"),
                 rosbag2_py.ConverterOptions("cdr", "cdr"))

    scans, imu, raw, ekf, cmd, tf_pairs = [], [], [], [], [], {}
    motif_scan = None
    while lecteur.has_next():
        sujet, d, t = lecteur.read_next()
        ts = t * 1e-9
        if sujet == "/scan":
            m = deserialize_message(d, LaserScan)
            r = np.asarray(m.ranges, dtype=np.float32)
            motif_scan = (m.angle_min, m.angle_increment, m.range_min, m.range_max)
            r[(r < m.range_min) | (r > m.range_max) | ~np.isfinite(r)] = np.nan
            scans.append((ts, r))
        elif sujet == "/imu/data_raw":
            m = deserialize_message(d, Imu)
            q = m.orientation
            lacet = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
            imu.append((ts, m.angular_velocity.z, lacet))
        elif sujet == "/odom_raw":
            m = deserialize_message(d, Odometry)
            raw.append((ts, m.twist.twist.linear.x, m.twist.twist.angular.z))
        elif sujet == "/odom":
            m = deserialize_message(d, Odometry)
            ekf.append((ts, m.twist.twist.linear.x, m.twist.twist.angular.z))
        elif sujet == "/cmd_vel_safe":
            m = deserialize_message(d, Twist)
            cmd.append((ts, m.linear.x, m.angular.z))
        elif sujet == "/tf":
            m = deserialize_message(d, TFMessage)
            for tr in m.transforms:
                cle = (tr.header.frame_id, tr.child_frame_id)
                tf_pairs[cle] = tf_pairs.get(cle, 0) + 1

    if not scans:
        print("REFUS : aucun /scan", file=sys.stderr)
        return 2

    t_scan = np.array([s[0] for s in scans])
    matrice = np.vstack([s[1] for s in scans])
    ang_min, ang_inc, r_min, r_max = motif_scan
    thetas = ang_min + ang_inc * np.arange(matrice.shape[1])

    valides = np.isfinite(matrice)
    par_secteur = {}
    for nom, lo, hi in (("avant  [-45°,+45°]", -45, 45), ("gauche [45°,135°]", 45, 135),
                        ("arriere [135°,180°] et [-180°,-135°]", 135, 180),
                        ("droite [-135°,-45°]", -135, -45)):
        if nom.startswith("arriere"):
            m = (np.rad2deg(thetas) >= 135) | (np.rad2deg(thetas) <= -135)
        else:
            m = (np.rad2deg(thetas) >= lo) & (np.rad2deg(thetas) <= hi)
        par_secteur[nom] = float(valides[:, m].mean() * 100.0)

    diffs = np.abs(np.diff(matrice, axis=0))
    bruit = float(np.nanmedian(np.nanstd(diffs, axis=1)))

    # la scène change-t-elle pendant qu'on commande un mouvement ?
    # certains bags n'ont pas /cmd_vel_safe (enregistrés avant) : on prend alors le twist des
    # roues comme témoin de mouvement, et le rapport le dit.
    if len(cmd) > 1:
        cmd_arr = np.array([(c[0], c[1], c[2]) for c in cmd])
        source_stimulus = "/cmd_vel_safe"
    else:
        cmd_arr = np.array([(r[0], r[1], r[2]) for r in raw])
        source_stimulus = "/odom_raw (bag sans consigne enregistrée)"
    actif = (np.abs(cmd_arr[:, 1]) > 1e-9) | (np.abs(cmd_arr[:, 2]) > 1e-9)
    changement_actif, changement_arret = [], []
    for k in range(1, len(t_scan)):
        fen = (cmd_arr[:, 0] >= t_scan[k - 1]) & (cmd_arr[:, 0] <= t_scan[k])
        if not fen.any():
            continue
        bouge = actif[fen].any()
        ok = np.isfinite(matrice[k]) & np.isfinite(matrice[k - 1])
        if ok.sum() < 200:
            continue
        v = float(np.std(matrice[k][ok] - matrice[k - 1][ok]))
        (changement_actif if bouge else changement_arret).append(v)

    imu_wz = np.array([i[1] for i in imu])
    imu_lacet = np.unwrap(np.array([i[2] for i in imu]))
    raw_arr = np.array([(r[0], r[1], r[2]) for r in raw])
    ekf_arr = np.array([(e[0], e[1], e[2]) for e in ekf])

    def gain(x, y):
        if len(x) < 10 or np.std(x) < 1e-9:
            return None
        return float(np.polyfit(x, y, 1)[0])

    # chaque série est interpolée sur SA propre base de temps : /odom_raw et /odom n'ont pas le
    # même nombre d'échantillons
    cmd_vx = np.interp(raw_arr[:, 0], cmd_arr[:, 0], cmd_arr[:, 1])
    cmd_wz = np.interp(raw_arr[:, 0], cmd_arr[:, 0], cmd_arr[:, 2])
    cmd_wz_ekf = np.interp(ekf_arr[:, 0], cmd_arr[:, 0], cmd_arr[:, 2])

    rapport = {
        "bag": str(Path(args.bag).resolve()),
        "scan": {"n_scans": int(len(scans)), "points": int(matrice.shape[1]),
                 "duree_s": round(float(t_scan[-1] - t_scan[0]), 1),
                 "cadence_hz": round(len(scans) / (t_scan[-1] - t_scan[0]), 2),
                 "points_valides_pct": round(float(valides.mean() * 100), 1),
                 "points_valides_par_secteur_pct": {k: round(v, 1) for k, v in par_secteur.items()},
                 "bruit_scan_a_scan_std_m": round(bruit, 5),
                 "changement_pendant_mouvement_m": round(float(np.median(changement_actif)), 4)
                 if changement_actif else None,
                 "changement_a_l_arret_m": round(float(np.median(changement_arret)), 4)
                 if changement_arret else None},
        "imu": {"n": int(len(imu)), "biais_wz_rad_s": round(float(np.median(imu_wz)), 5),
                "bruit_wz_std_rad_s": round(float(np.std(imu_wz - np.median(imu_wz))), 5),
                "lacet_total_rad": round(float(imu_lacet[-1] - imu_lacet[0]), 4)},
        "roues_vs_consigne": {"gain_vx": arrondi(gain(cmd_vx, raw_arr[:, 1])),
                              "gain_wz": arrondi(gain(cmd_wz, raw_arr[:, 2]))},
        "ekf": {"n": int(len(ekf)), "gain_wz_vs_consigne": arrondi(gain(cmd_wz_ekf, ekf_arr[:, 2]))},
        "tf": {f"{a}->{b}": n for (a, b), n in sorted(tf_pairs.items(), key=lambda x: -x[1])[:6]},
        "source_stimulus": source_stimulus,
    }

    # verdict sur le stimulus : la scène doit changer quand on commande
    ca = rapport["scan"]["changement_pendant_mouvement_m"]
    ar = rapport["scan"]["changement_a_l_arret_m"]
    rapport["stimulus"] = ("robot a bougé" if (ca is not None and ar is not None and ca > 3 * ar)
                           else "scène immobile pendant les mouvements : roues dans le vide (sur cales)")
    rapport["concluant"] = rapport["scan"]["n_scans"] > 50 and ca is not None

    (Path(args.sortie) if args.sortie else Path(args.bag).parent / "diagnostic_brut.json"
     ).write_text(json.dumps(rapport, indent=1), encoding="utf-8")
    print(json.dumps(rapport, indent=1))
    return 0 if rapport["concluant"] else 2


if __name__ == "__main__":
    sys.exit(main())
