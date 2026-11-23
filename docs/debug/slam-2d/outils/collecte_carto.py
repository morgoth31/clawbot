#!/usr/bin/env python3
"""Collecte brute : on roule réellement, on enregistre tout, on sauvegarde la carte.

Séquence : enregistrement de toutes les données brutes, tour de la pièce (côtés et quarts de tour
formant une boucle fermée), balayage lent, puis sauvegarde de la carte par le service.
Aucune analyse fine ici : le but est d'obtenir **les données les plus brutes possible** pour
comprendre, hors robot, le bruit et les erreurs qui empêchent une carte propre.

    outils/collecte_carto.py --sortie <dossier> [--domaine 28] [--cotes 3] [--vx 0.18]

Sauvegarde aussi le résumé de ce qui a été effectivement enregistré (comptages par topic) : une
collecte qui n'a rien capturé doit le dire, pas se terminer sur un code 0.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[4]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

TOPICS = ["/scan", "/imu/data_raw", "/odom_raw", "/odom", "/tf", "/tf_static",
          "/cmd_vel_safe", "/joint_states"]


def plan(cotes: int, vx: float, wz: float, duree: float):
    """Boucle fermée : cotes translations bornées, quarts de tour bornés."""
    g = []
    for i in range(4):
        for j in range(cotes):
            g.append((vx, 0.0, duree, "côté %d/%d" % (i + 1, j + 1)))
        g.append((0.0, wz, duree, "quart de tour %d" % (i + 1)))
    g.append((0.0, 0.50, 3.0, "demi-tour rapide"))
    g.append((0.0, -0.50, 3.0, "demi-tour rapide inverse"))
    g.append((0.0, 0.15, 3.0, "balayage lent"))
    return g


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--domaine", default="28")
    ap.add_argument("--cotes", type=int, default=3, help="rafales de 3 s par côté")
    ap.add_argument("--vx", type=float, default=0.18)
    ap.add_argument("--wz", type=float, default=0.52, help="rad/s pour un quart de tour en 3 s")
    ap.add_argument("--duree", type=float, default=3.0)
    ap.add_argument("--pause", type=float, default=0.8)
    args = ap.parse_args()

    from bridge_mcp.ros_layer import RosLayer

    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    bag = sortie / "bag"
    if bag.exists():
        print("REFUS : %s existe déjà" % bag, file=sys.stderr)
        return 2

    cmd = ("source /opt/ros/humble/setup.bash >/dev/null 2>&1 && exec ros2 bag record -o %s %s"
           % (bag, " ".join(TOPICS)))
    rec = subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,
                           env={**os.environ, "ROS_DOMAIN_ID": args.domaine})
    time.sleep(12)
    if rec.poll() is not None:
        print("REFUS : enregistrement non démarré", file=sys.stderr)
        return 2

    couche = RosLayer(domain_id=args.domaine, timeout=40.0)
    gestes = plan(args.cotes, args.vx, args.wz, args.duree)
    t_debut = time.time()
    try:
        for i, (vx, wz, duree, libelle) in enumerate(gestes, 1):
            print("%2d/%d  %-20s vx %+0.3f wz %+0.3f  %.1f s"
                  % (i, len(gestes), libelle, vx, wz, duree), flush=True)
            try:
                couche.move_base(vx, wz, duree)
            except Exception as exc:                    # noqa: BLE001
                print("      REFUS :", exc, flush=True)
            time.sleep(args.pause)
    finally:
        time.sleep(5)
        rec.send_signal(signal.SIGINT)
        rec.wait(timeout=120)
        time.sleep(3)

    base = sortie / "carte"
    svc = ("source /opt/ros/humble/setup.bash >/dev/null 2>&1 && ros2 service call "
           "/slam_toolbox/save_map slam_toolbox/srv/SaveMap \"{name: {data: '%s'}}\"" % base)
    out = subprocess.run(["bash", "-c", svc], capture_output=True, text=True, timeout=120,
                         env={**os.environ, "ROS_DOMAIN_ID": args.domaine})
    ok_carte = base.with_suffix(".pgm").is_file()

    info = subprocess.run(["bash", "-c",
                           "source /opt/ros/humble/setup.bash >/dev/null 2>&1 && "
                           "ros2 bag info %s" % bag],
                          capture_output=True, text=True, timeout=120,
                          env={**os.environ, "ROS_DOMAIN_ID": args.domaine})
    (sortie / "bag_info.txt").write_text(info.stdout + info.stderr, encoding="utf-8")
    tailles = {p.name: p.stat().st_size for p in bag.glob("*")}

    resume = {"duree_gestes_s": round(time.time() - t_debut, 1), "gestes": len(gestes),
              "carte_ecrite": ok_carte,
              "carte_octets": base.with_suffix(".pgm").stat().st_size if ok_carte else 0,
              "bag": tailles, "topics_demandes": TOPICS,
              "service_carte": (out.stdout or out.stderr).strip()[-200:]}
    (sortie / "resume.json").write_text(json.dumps(resume, indent=1), encoding="utf-8")
    print(json.dumps(resume, indent=1))

    if not ok_carte:
        print("REFUS : la carte n'a pas été écrite", file=sys.stderr)
        return 2
    n_topics = len([l for l in info.stdout.splitlines() if "Topic:" in l or l.strip().startswith("/")])
    print("topics dans le bag :", n_topics)
    return 0


if __name__ == "__main__":
    sys.exit(main())
