#!/usr/bin/env python3
"""Compteur du banc SLAM : scans publiés, scans traités, carte courante.

Rôle : fournir les trois mesures du §1 du prompt SLAM-M01 sans dépendre d'une sauvegarde
par service (qui course la fin du bag et rend parfois `result=255`) ni d'un fichier de
journal dont le format peut changer.

- `/scan` : nombre de scans **publiés** par le rejeu — c'est le stimulus, il doit être non nul ;
- `/pose` : un message par scan **effectivement intégré au graphe**
  (`SlamToolbox::publishPose` n'est appelé que si `processed == true`, source 2.6.10) ;
- `/map` : la grille, réécrite à **chaque** mise à jour (fichier .pgm + .yaml), sans
  attendre la fin du rejeu. Le dernier fichier écrit est donc la carte finale.

L'instrument refuse de conclure : si `/pose` est muet alors que `/scan` a publié, le code de
sortie est 2 et le JSON porte `concluant: false`.
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped
from nav_msgs.msg import OccupancyGrid
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import LaserScan

ETAT = {"n_scan": 0, "n_pose": 0, "n_map": 0,
        "t_scan_premier": None, "t_scan_dernier": None,
        "t_pose_premier": None, "t_pose_dernier": None,
        "cadre": None, "md5": None}
ARRET = {"demande": False}


def _stamp(msg) -> float:
    return msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9


class Compteur(Node):
    def __init__(self, sortie: Path) -> None:
        super().__init__("compteur_slam")
        self.sortie = sortie
        qos_map = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(LaserScan, "/scan", self._scan,
                                 QoSProfile(depth=50, reliability=ReliabilityPolicy.BEST_EFFORT))
        self.create_subscription(PoseWithCovarianceStamped, "/pose", self._pose, 200)
        self.create_subscription(OccupancyGrid, "/map", self._map, qos_map)

    def _scan(self, msg: LaserScan) -> None:
        ETAT["n_scan"] += 1
        t = _stamp(msg)
        if ETAT["t_scan_premier"] is None:
            ETAT["t_scan_premier"] = t
        ETAT["t_scan_dernier"] = t

    def _pose(self, msg: PoseWithCovarianceStamped) -> None:
        ETAT["n_pose"] += 1
        t = _stamp(msg)
        ETAT.setdefault("t_poses", []).append(round(t, 4))
        if ETAT["t_pose_premier"] is None:
            ETAT["t_pose_premier"] = t
        ETAT["t_pose_dernier"] = t

    def _map(self, msg: OccupancyGrid) -> None:
        ETAT["n_map"] += 1
        largeur, hauteur = msg.info.width, msg.info.height
        ETAT["cadre"] = {"largeur": largeur, "hauteur": hauteur,
                         "resolution": msg.info.resolution,
                         "origine_x": round(msg.info.origin.position.x, 4),
                         "origine_y": round(msg.info.origin.position.y, 4)}
        pixels = bytearray(largeur * hauteur)
        for i, valeur in enumerate(msg.data):
            pixels[i] = 205 if valeur < 0 else max(0, min(255, 255 - int(round(valeur * 255 / 100))))
        pgm = self.sortie / "carte.pgm"
        pgm.with_suffix(".pgm.tmp").write_bytes(
            f"P5\n{largeur} {hauteur}\n255\n".encode() + bytes(pixels))
        pgm.with_suffix(".pgm.tmp").replace(pgm)
        origine = msg.info.origin.position
        (self.sortie / "carte.yaml").write_text(
            f"image: carte.pgm\nmode: trinary\nresolution: {msg.info.resolution}\n"
            f"origin: [{origine.x:.3f}, {origine.y:.3f}, 0.000]\n"
            "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="dossier de sortie")
    args = ap.parse_args()
    sortie = Path(args.out)
    sortie.mkdir(parents=True, exist_ok=True)

    rclpy.init()
    noeud = Compteur(sortie)

    def _stop(_sig, _frame):
        ARRET["demande"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    # Laisse la découverte DDS s'établir avant que le premier scan n'arrive.
    for _ in range(20):
        rclpy.spin_once(noeud, timeout_sec=0.1)
    print("pret", flush=True)

    while not ARRET["demande"] and rclpy.ok():
        rclpy.spin_once(noeud, timeout_sec=0.2)

    concluant = ETAT["n_pose"] > 0 and ETAT["n_map"] > 0
    ETAT["concluant"] = concluant
    ETAT["motif"] = ("ok" if concluant else
                     "aucun scan traite (/pose muet) ou aucune carte (/map muet)")
    pgm = sortie / "carte.pgm"
    if pgm.is_file():
        import hashlib
        ETAT["md5"] = hashlib.md5(pgm.read_bytes()).hexdigest()
    (sortie / "compteur.json").write_text(json.dumps(ETAT, indent=1, sort_keys=True),
                                          encoding="utf-8")
    print(json.dumps(ETAT, sort_keys=True), flush=True)
    noeud.destroy_node()
    rclpy.shutdown()
    return 0 if concluant else 2


if __name__ == "__main__":
    sys.exit(main())
