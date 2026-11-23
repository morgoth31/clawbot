#!/usr/bin/env python3
"""Mode de test autonome du déplacement — utilisable robot sur cales.

Ce que ce mode mesure, et pourquoi c'est possible sur cales :
- **la chaîne de commande** : chaque geste demandé arrive-t-il sur `/cmd_vel_safe`, avec la bonne
  valeur, et se termine-t-il par un zéro ?
- **l'odométrie contre la consigne** : ∫consigne dt contre le déplacement publié par `/odom`.
  Sur cales les roues tournent librement : le rapport révèle l'échelle réelle des roues.
- **roues contre IMU** : sur cales le robot ne tourne pas, donc le lacet de l'IMU ne doit pas
  bouger alors que le lacet d'odométrie, lui, suit les roues. L'écart mesure exactement ce que la
  fusion doit corriger, sans avoir besoin de déplacer le robot.
- **le plancher de bruit du lidar** : la scène est immobile, donc tout écart d'un scan à l'autre
  est du bruit. C'est la référence « arrêt » de G1.

Usage :
    outils/mode_test.py --sortie <dossier> [--domaine 28] [--pause 2.5] [--sans-gestes]

Sortie : `bag/` (enregistrement), `gestes.csv`, `rapport.json`, `rapport.md`, code de sortie 0 si
toutes les mesures sont concluantes, 2 sinon (une mesure sans stimulus n'est pas un succès).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import signal
import subprocess
import sys
import time
from pathlib import Path

# racine du dépôt : docs/debug/slam-2d/outils -> 4 niveaux au-dessus
RACINE = Path(__file__).resolve().parents[4]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

# (vx m/s, wz rad/s, durée s, libellé)
GESTES = [
    (0.000, +0.10, 0.5, "rotation sens 1"),
    (0.000, -0.10, 0.5, "rotation sens 2"),
    (0.030, 0.000, 0.6, "translation avant"),
    (-0.030, 0.000, 0.6, "translation arrière"),
    (0.030, +0.10, 0.5, "mélange avant + sens 1"),
    (-0.030, -0.10, 0.5, "mélange arrière + sens 2"),
    (0.050, 0.000, 1.0, "avance plus longue"),
]
# /odom_raw : l'odométrie des roues telle que le pilote la publie, AVANT l'EKF. Sur cales
# c'est la seule mesure qui parle des roues : /odom, lui, est un mélange EKF de roues qui
# tournent et d'une IMU immobile.
TOPICS = ["/scan", "/odom", "/odom_raw", "/imu/data_raw", "/tf", "/tf_static",
          "/cmd_vel_safe"]


def demarrer_enregistrement(dossier: Path, domaine: str) -> subprocess.Popen:
    cmd = ("source /opt/ros/humble/setup.bash >/dev/null 2>&1 && "
           "exec ros2 bag record -o %s %s" % (dossier, " ".join(TOPICS)))
    return subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            env={**__import__("os").environ, "ROS_DOMAIN_ID": domaine})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--domaine", default="28")
    ap.add_argument("--pause", type=float, default=2.5)
    ap.add_argument("--sans-gestes", action="store_true")
    args = ap.parse_args()

    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    bag = sortie / "bag"
    if bag.exists():
        print("REFUS : %s existe déjà" % bag, file=sys.stderr)
        return 2

    from bridge_mcp.ros_layer import RosLayer

    couche = RosLayer(domain_id=args.domaine, timeout=30.0)
    rec = demarrer_enregistrement(bag, args.domaine)
    time.sleep(10)                      # découverte DDS + démarrage du writer
    if rec.poll() is not None:
        print("REFUS : l'enregistrement n'a pas démarré", file=sys.stderr)
        return 2

    lignes = []
    try:
        for i, (vx, wz, duree, libelle) in enumerate(GESTES, 1):
            t0 = time.time()
            etat = "ok"
            try:
                res = couche.move_base(vx, wz, duree)
                messages = res["messages"]
            except Exception as exc:                       # noqa: BLE001
                etat, messages = "REFUS %s" % exc, 0
            t1 = time.time()
            print("%2d/%d  %-26s vx %+0.3f wz %+0.3f  %.1f s  -> %s"
                  % (i, len(GESTES), libelle, vx, wz, duree, etat))
            lignes.append({"i": i, "libelle": libelle, "vx": vx, "wz": wz, "duree": duree,
                           "t0": t0, "t1": t1, "etat": etat, "messages": messages})
            time.sleep(args.pause)
    finally:
        rec.send_signal(signal.SIGINT)
        rec.wait(timeout=60)
        time.sleep(2)

    with (sortie / "gestes.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)

    # ── dépouillement ────────────────────────────────────────────────────────────
    import numpy as np
    import rosbag2_py
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from rclpy.serialization import deserialize_message
    from sensor_msgs.msg import Imu, LaserScan

    lecteur = rosbag2_py.SequentialReader()
    lecteur.open(rosbag2_py.StorageOptions(uri=str(bag), storage_id="sqlite3"),
                 rosbag2_py.ConverterOptions("cdr", "cdr"))
    cmd, od, od_raw, imu, scans = [], [], [], [], []
    while lecteur.has_next():
        sujet, donnees, _t = lecteur.read_next()
        t_stockage = _t * 1e-9
        if sujet == "/cmd_vel_safe":
            m = deserialize_message(donnees, Twist)   # Twist n'a pas d'entête : temps du bag
            cmd.append((t_stockage, m.linear.x, m.angular.z))
        elif sujet == "/odom":
            m = deserialize_message(donnees, Odometry)
            q = m.pose.pose.orientation
            lacet = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
            od.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9,
                       m.twist.twist.linear.x, m.twist.twist.angular.z))
        elif sujet == "/odom_raw":
            m = deserialize_message(donnees, Odometry)
            q = m.pose.pose.orientation
            lacet = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
            od_raw.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9,
                           m.twist.twist.linear.x, m.twist.twist.angular.z))
        elif sujet == "/imu/data_raw":
            m = deserialize_message(donnees, Imu)
            q = m.orientation
            lacet = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
            imu.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9, lacet,
                        m.angular_velocity.z))
        elif sujet == "/scan":
            m = deserialize_message(donnees, LaserScan)
            r = np.asarray(m.ranges, dtype=np.float32)
            r[(r < m.range_min) | (r > m.range_max) | ~np.isfinite(r)] = np.nan
            scans.append((m.header.stamp.sec + m.header.stamp.nanosec * 1e-9, r))

    if not od or not cmd or not scans:
        print("REFUS : bag incomplet (cmd %d, odom %d, scans %d)" % (len(cmd), len(od), len(scans)),
              file=sys.stderr)
        return 2

    cmd = [c for c in cmd if c[0] > 0]
    od_t = np.array([o[0] for o in od])
    od_vx = np.array([o[1] for o in od])
    od_wz = np.array([o[2] for o in od])
    raw_t = np.array([r[0] for r in od_raw]) if od_raw else np.array([])
    raw_vx = np.array([r[1] for r in od_raw]) if od_raw else np.array([])
    raw_wz = np.array([r[2] for r in od_raw]) if od_raw else np.array([])
    imu_t = np.array([i[0] for i in imu]) if imu else np.array([])
    imu_l = np.unwrap(np.array([i[1] for i in imu])) if imu else np.array([])

    # ── segmentation par la consigne : des rafales non nulles séparées par des zéros ──────
    rafales, courante = [], []
    for t, vx, wz in cmd:
        actif = abs(vx) > 1e-9 or abs(wz) > 1e-9
        if actif:
            if courante and t - courante[-1][0] > 0.20:      # coupure entre deux gestes
                rafales.append(courante)
                courante = []
            courante.append((t, vx, wz))
        elif courante and t - courante[-1][0] > 0.20:
            rafales.append(courante)
            courante = []
    if courante:
        rafales.append(courante)
    rafales = [r for r in rafales if len(r) >= 3]
    print("\nrafales non nulles trouvées dans le bag : %d (gestes demandés : %d)"
          % (len(rafales), len(lignes)))

    mesures = []
    for i, r in enumerate(rafales):
        t_deb, t_fin = r[0][0], r[-1][0]
        vx_moy = float(np.mean([x[1] for x in r]))
        wz_moy = float(np.mean([x[2] for x in r]))
        duree = t_fin - t_deb
        a, b = t_deb, t_fin + 0.5                      # +0,5 s pour voir la réponse mécanique
        m_od = (od_t >= a) & (od_t <= b)
        m_imu = (imu_t >= a) & (imu_t <= b) if imu_t.size else np.zeros(0, dtype=bool)
        m_raw = (raw_t >= a) & (raw_t <= b) if raw_t.size else np.zeros(0, dtype=bool)
        raw_v = float(np.median(raw_vx[m_raw])) if m_raw.sum() > 2 else None
        raw_w = float(np.median(raw_wz[m_raw])) if m_raw.sum() > 2 else None
        ekf_v = float(np.median(od_vx[m_od])) if m_od.sum() > 2 else None
        ekf_w = float(np.median(od_wz[m_od])) if m_od.sum() > 2 else None
        dyaw_imu = float(imu_l[m_imu][-1] - imu_l[m_imu][0]) if m_imu.sum() > 1 else None
        libelle = lignes[i]["libelle"] if i < len(lignes) else "geste %d (non prévu)" % (i + 1)
        mesures.append({"geste": libelle, "n_consignes": len(r), "duree_obs_s": duree,
                        "cons_vx": vx_moy, "cons_wz": wz_moy,
                        "roues_vx": raw_v, "roues_wz": raw_w,
                        "ekf_vx": ekf_v, "ekf_wz": ekf_w,
                        "imu_dlacet_rad": dyaw_imu,
                        "ratio_roues_vx": (raw_v / vx_moy) if (raw_v is not None and vx_moy) else None,
                        "ratio_roues_wz": (raw_w / wz_moy) if (raw_w is not None and wz_moy) else None,
                        "etat": lignes[i]["etat"] if i < len(lignes) else "?"})

    # plancher de bruit du lidar : écart-type des différences entre scans consécutifs
    bruit = None
    if len(scans) > 5:
        diffs = []
        for k in range(1, min(len(scans), 400)):
            a, b = scans[k - 1][1], scans[k][1]
            ok = np.isfinite(a) & np.isfinite(b)
            if ok.sum() > 200:
                diffs.append(float(np.std(a[ok] - b[ok])))
        bruit = float(np.median(diffs)) if diffs else None

    concluant = (len(mesures) == len(lignes)
                 and all(m["n_consignes"] >= 3 and m["roues_vx"] is not None for m in mesures)
                 and bruit is not None)
    rapport = {"domaine": args.domaine, "gestes": mesures, "bruit_scan_std_m": bruit,
               "n_scans": len(scans), "n_odom": len(od), "n_imu": len(imu),
               "concluant": concluant}
    (sortie / "rapport.json").write_text(json.dumps(rapport, indent=1), encoding="utf-8")

    lignes_md = ["| geste | rafale | consigne vx / wz | roues `/odom_raw` vx / wz | "
                 "rapport roues/consigne | EKF `/odom` vx / wz | IMU dψ |",
                 "|---|---|---|---|---|---|---|"]
    for m in mesures:
        lignes_md.append("| %s | %d | %+.3f / %+.3f | %s | %s | %s | %s |" % (
            m["geste"], m["n_consignes"], m["cons_vx"], m["cons_wz"],
            ("%+.3f / %+.3f" % (m["roues_vx"], m["roues_wz"]))
            if m["roues_vx"] is not None else "—",
            ("%s / %s" % (("%.2f" % m["ratio_roues_vx"]) if m["ratio_roues_vx"] is not None else "—",
                          ("%.2f" % m["ratio_roues_wz"]) if m["ratio_roues_wz"] is not None else "—")),
            ("%+.3f / %+.3f" % (m["ekf_vx"], m["ekf_wz"]))
            if m["ekf_vx"] is not None else "—",
            ("%+.4f" % m["imu_dlacet_rad"]) if m["imu_dlacet_rad"] is not None else "—"))
    (sortie / "rapport.md").write_text(
        "# Mode de test — chaîne de commande, odométrie, bruit lidar\n\n"
        + "\n".join(lignes_md)
        + "\n\nBruit scan à scan (écart-type médian) : %s m\n\nConcluant : %s\n"
          % (("%.4f" % bruit) if bruit is not None else "—", concluant), encoding="utf-8")

    print("\n" + "\n".join(lignes_md))
    print("\nbruit scan à scan :", bruit, "m | concluant :", concluant)
    print("rapport :", sortie / "rapport.md")
    return 0 if concluant else 2


if __name__ == "__main__":
    sys.exit(main())
