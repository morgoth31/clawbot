#!/usr/bin/env python3
"""Relever les faits d'un démarrage de simulation et rendre un verdict.

Cette sonde ne répare rien, ne relance rien, ne contourne rien : elle observe pendant une fenêtre
bornée, capture ce qu'elle voit, et laisse le jugement à `clawbot_sim.sonde_demarrage.juger`.

Deux niveaux :
  - `legeres` : topics, fréquences, comptage des retours, /clock. Aucun appel de service Gazebo — les
    services d'état peuvent bloquer le serveur qu'on mesure, et la campagne finale 10/10 doit se faire
    avec ce niveau ;
  - `lourdes` : ajoute services, liste des modèles, nœuds ROS. Réservé au diagnostic d'un échec.

Provenance : conteneur `clawbot/lab-desktop:humble`, ROS_DOMAIN_ID=30, monde `piece.sdf` par défaut.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import rclpy
from nav_msgs.msg import Odometry
from rosgraph_msgs.msg import Clock
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan


def cmd(*args: str, limite: float = 10.0) -> str:
    """Commande externe bornée par un délai dur ; rend la sortie, ou une chaîne vide si expirée."""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=limite).stdout
    except subprocess.TimeoutExpired:
        return ""


def relever(limite: float) -> dict:
    rclpy.init()
    noeud = rclpy.create_node("mesure_demarrage")
    faits = {"odom_messages": 0, "scan_messages": 0, "scan_valeurs": 0, "scan_nan": 0,
             "scan_frequence_hz": 0.0, "retours_valides": 0, "retours_total": 0}
    premiere = None

    noeud.create_subscription(
        Odometry, "/odom",
        lambda _m: faits.__setitem__("odom_messages", faits["odom_messages"] + 1), 10)

    def sur_scan(msg: LaserScan) -> None:
        nonlocal premiere
        maintenant = time.monotonic()
        premiere = premiere or maintenant
        faits["scan_messages"] += 1
        faits["scan_valeurs"] = len(msg.ranges)
        faits["scan_nan"] = sum(1 for r in msg.ranges if math.isnan(r))
        faits["retours_total"] = len(msg.ranges)
        # Un rayon `inf` n'est pas une erreur : il n'y a simplement pas d'obstacle dans cette
        # direction. On compte les retours exploitables, pas les « rayons valides » au sens ancien.
        faits["retours_valides"] = sum(1 for r in msg.ranges if math.isfinite(r) and r > 0.05)
        duree = maintenant - premiere
        if duree > 1.0:
            faits["scan_frequence_hz"] = round(faits["scan_messages"] / duree, 2)

    # QoS « capteur » (best effort) : le LiDAR simulé publie en best effort, un abonnement fiable
    # reçoit zéro message et se croit muet. Mesuré le 2027-01-01 : « incompatible QoS » puis 0 scan.
    noeud.create_subscription(LaserScan, "/scan", sur_scan, qos_profile_sensor_data)

    # Facteur temps réel : temps simulé écoulé / temps mural écoulé, sur la fenêtre de mesure.
    bornes = {}

    def sur_clock(msg) -> None:
        maintenant = time.monotonic()
        simule = msg.clock.sec + msg.clock.nanosec / 1e9
        if "debut" not in bornes:
            bornes["debut"] = (maintenant, simule)
        bornes["fin"] = (maintenant, simule)

    noeud.create_subscription(Clock, "/clock", sur_clock, 10)

    fin = time.monotonic() + limite
    while time.monotonic() < fin and faits["odom_messages"] == 0 and faits["scan_messages"] == 0:
        rclpy.spin_once(noeud, timeout_sec=0.2)
    # Fenêtre de mesure fixe et bornée : on ne prolonge pas l'attente pour « laisser une chance ».
    fin = time.monotonic() + 6.0
    while time.monotonic() < fin:
        rclpy.spin_once(noeud, timeout_sec=0.2)
    # L'odométrie ne publie qu'en mouvement : c'est l'éditeur qui prouve la chaîne, pas un message.
    faits["odom_editeurs"] = noeud.count_publishers("/odom")
    faits["scan_editeurs"] = noeud.count_publishers("/scan")
    if "debut" in bornes and "fin" in bornes:
        d_mural = bornes["fin"][0] - bornes["debut"][0]
        d_simule = bornes["fin"][1] - bornes["debut"][1]
        faits["rtf"] = round(d_simule / d_mural, 3) if d_mural > 0.5 else None
    noeud.destroy_node()
    rclpy.shutdown()
    return faits


def main() -> int:
    parseur = argparse.ArgumentParser()
    parseur.add_argument("--sortie", required=True, help="répertoire où écrire faits et verdict")
    parseur.add_argument("--monde", default="piece.sdf", help="fichier de monde demandé au lancement")
    parseur.add_argument("--limite", type=float, default=120.0, help="délai de démarrage, en secondes")
    parseur.add_argument("--sondes", choices=("legeres", "lourdes"), default="legeres")
    args = parseur.parse_args()

    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    monde = Path(args.monde).stem

    faits = relever(args.limite)
    # Présence du modèle : la liste des modèles fait foi. `/model/clawbot/cmd_vel` est annoncé
    # par le pont ros_gz_bridge (qui s'y abonne) même sans modèle : ce topic ne prouve rien.
    faits["modele_present"] = "clawbot" in cmd("ign", "model", "--list")
    # Horloge lue côté Gazebo. `None` veut dire « illisible », pas « figée » : le 2027-01-01, un
    # essai a rendu ce topic muet pendant que /clock ROS avançait (RTF 0,958) — conclure « figée »
    # était donc une erreur de mesure, pas un défaut du banc.
    lecture = cmd("ign", "topic", "-e", "-t", f"/world/{monde}/clock", "-n", "2", limite=8).strip()
    faits["horloge_simulee_s"] = 1.0 if lecture else None
    (sortie / "topics.txt").write_text(cmd("ign", "topic", "-l", limite=8))

    if args.sondes == "lourdes":
        services = cmd("ign", "service", "-l")
        (sortie / "services.txt").write_text(services)
        (sortie / "modeles.txt").write_text(cmd("ign", "model", "--list"))
        (sortie / "noeuds.txt").write_text(cmd("ros2", "node", "list", limite=15))
        (sortie / "topics_ros.txt").write_text(cmd("ros2", "topic", "list", limite=15))
        # Mondes effectivement servis : distingue « monde faux » de « serveur muet ».
        faits["mondes_servis"] = sorted({ligne.split("/")[2] for ligne in services.splitlines()
                                        if ligne.startswith("/world/") and ligne.count("/") >= 2})

    sys.path.insert(0, "/ws/clawbot_sim")
    from clawbot_sim.sonde_demarrage import juger

    statut, motif = juger(faits, monde)
    (sortie / "faits.json").write_text(json.dumps(faits, indent=2, ensure_ascii=False) + "\n")
    (sortie / "verdict.json").write_text(json.dumps(
        {"statut": statut, "motif": motif, "monde": monde, "sondes": args.sondes},
        indent=2, ensure_ascii=False) + "\n")
    print(f"{statut.upper()} : {motif or 'demarrage complet'} — {faits}")
    return 0 if statut == "vert" else 1


if __name__ == "__main__":
    sys.exit(main())
