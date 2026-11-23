#!/usr/bin/env python3
"""Analyse des covariances d'odométrie : ce qui entre dans la fusion et avec quel poids.

Le filtre de robot_localization ne pèse pas les capteurs « à la main » : la matrice de bruit de
mesure R est lue dans la **covariance du message**, et le bruit de processus Q vient des
paramètres `*_process_noise_covariance` (défauts du paquet si absents du YAML). Ce script relève,
dans un bag, les valeurs publiées et ce qu'elles impliquent :

  /odom_raw   covariance du twist (vx, vy, vyaw) : constante ou variable ?
  /imu        covariance de la vitesse angulaire (wz)
  /odom       covariance de pose et de twist du filtre : point de départ et croissance

    outils/analyse_covariances.py --bag <dossier> [--sortie json]

Aucune valeur n'est supposée : tout est lu dans les messages, et comparé à la dispersion mesurée
du signal (bruit réel), parce qu'une covariance déclarée fausse est précisément ce qui fait mal
fusionner.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import rosbag2_py
from nav_msgs.msg import Odometry
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import Imu

# index dans les tableaux de covariance (row-major, 6x6)
IDX = {"x": 0, "y": 7, "yaw": 35, "vx": 0, "vy": 7, "vyaw": 35}


def resume(valeurs):
    v = np.asarray(valeurs, dtype=float)
    if v.size == 0:
        return None
    if np.allclose(v, v[0]):
        return {"valeur": float(v[0]), "constante": True, "n": int(v.size)}
    return {"min": float(v.min()), "max": float(v.max()), "mediane": float(np.median(v)),
            "constante": False, "n": int(v.size)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bag", required=True)
    ap.add_argument("--sortie")
    args = ap.parse_args()

    lecteur = rosbag2_py.SequentialReader()
    lecteur.open(rosbag2_py.StorageOptions(uri=args.bag, storage_id="sqlite3"),
                 rosbag2_py.ConverterOptions("cdr", "cdr"))

    raw_vx, raw_vy, raw_vyaw = [], [], []
    raw_twist, raw_cov = [], []
    imu_wz_cov, imu_wz = [], []
    ekf_pose_cov = {"x": [], "y": [], "yaw": []}
    ekf_twist_cov = {"vx": [], "vyaw": []}
    t_ekf = []

    while lecteur.has_next():
        sujet, d, t = lecteur.read_next()
        if sujet == "/odom_raw":
            m = deserialize_message(d, Odometry)
            c = m.twist.covariance
            raw_vx.append(c[IDX["vx"]])
            raw_vy.append(c[IDX["vy"]])
            raw_vyaw.append(c[IDX["vyaw"]])
            raw_twist.append((m.twist.twist.linear.x, m.twist.twist.linear.y,
                              m.twist.twist.angular.z))
            raw_cov.append(list(c))
        elif sujet == "/imu/data_raw":
            m = deserialize_message(d, Imu)
            imu_wz_cov.append(m.angular_velocity_covariance[8])
            imu_wz.append(m.angular_velocity.z)
        elif sujet == "/odom":
            m = deserialize_message(d, Odometry)
            for cle, ix in (("x", 0), ("y", 7), ("yaw", 35)):
                ekf_pose_cov[cle].append(m.pose.covariance[ix])
            ekf_twist_cov["vx"].append(m.twist.covariance[0])
            ekf_twist_cov["vyaw"].append(m.twist.covariance[35])
            t_ekf.append(t * 1e-9)

    tw = np.array(raw_twist) if raw_twist else np.zeros((0, 3))
    rapport = {
        "bag": str(Path(args.bag).resolve()),
        "odom_raw_covariance_twist": {"vx": resume(raw_vx), "vy": resume(raw_vy),
                                      "vyaw": resume(raw_vyaw)},
        "odom_raw_dispersion_mesuree": {
            "vx_std": float(np.std(tw[:, 0])) if len(tw) else None,
            "vy_std": float(np.std(tw[:, 1])) if len(tw) else None,
            "vyaw_std": float(np.std(tw[:, 2])) if len(tw) else None},
        "imu_covariance_wz": resume(imu_wz_cov),
        "imu_wz_std_mesure": float(np.std(imu_wz)) if imu_wz else None,
        "ekf_pose_covariance": {k: resume(v) for k, v in ekf_pose_cov.items()},
        "ekf_twist_covariance": {k: resume(v) for k, v in ekf_twist_cov.items()},
    }
    if len(t_ekf) > 10:
        dt = t_ekf[-1] - t_ekf[0]
        rapport["ekf_croissance"] = {
            "duree_s": round(float(dt), 1),
            "var_x_debut": float(ekf_pose_cov["x"][0]),
            "var_x_fin": float(ekf_pose_cov["x"][-1]),
            "var_yaw_debut": float(ekf_pose_cov["yaw"][0]),
            "var_yaw_fin": float(ekf_pose_cov["yaw"][-1]),
            "ecart_type_x_fin_m": float(np.sqrt(max(0.0, ekf_pose_cov["x"][-1]))),
            "ecart_type_yaw_fin_rad": float(np.sqrt(max(0.0, ekf_pose_cov["yaw"][-1]))),
            "croissance_var_x_par_s": (float(ekf_pose_cov["x"][-1] - ekf_pose_cov["x"][0]) / dt)
            if dt > 0 else None}

    if args.sortie:
        Path(args.sortie).write_text(json.dumps(rapport, indent=1), encoding="utf-8")
    print(json.dumps(rapport, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
