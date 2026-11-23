#!/usr/bin/env python3
"""Point d'entrée en ligne de commande de la primitive de déplacement bornée (REQ-MCP-008).

Pourquoi il existe : l'outil MCP `move_base` n'apparaît dans une session qu'après déploiement du
pont **et** renégociation du catalogue d'outils. Pour une séance de calibration, il faut pouvoir
commander tout de suite, avec les mêmes bornes, les mêmes refus et une trace écrite — sans jamais
construire un Twist à la main.

    python3 -m bridge_mcp.cli_move --vx 0.04 --dur 1.0 --justification "seance J5, geste 3"

Rien n'est publié ici : la construction de la rafale et tous les contrôles sont dans
`ros_layer.RosLayer.move_base` (bornes 0,06 m/s et 0,25 rad/s, durée [0,2 ; 3,0] s, rafale de
20 Hz autolimitée, puis Twist nul). Ce module ajoute : justification obligatoire, domaine lisible,
journal d'audit en CSV, et code de sortie non nul en cas de refus.

Codes de sortie : 0 exécuté, 2 argument manquant, 3 refusé par les bornes, 4 couche ROS muette.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

DEFAUT_JOURNAL = Path.home() / ".local" / "state" / "clawbot" / "move_base.csv"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Déplacement borné de la base (REQ-MCP-008).")
    ap.add_argument("--vx", type=float, default=0.0, help="vitesse linéaire, m/s (|vx| <= 0,06)")
    ap.add_argument("--vz", type=float, default=0.0, help="vitesse angulaire, rad/s (|vz| <= 0,25)")
    ap.add_argument("--dur", type=float, default=1.0, help="durée, s (0,2 à 3,0)")
    ap.add_argument("--justification", default="", help="obligatoire : pourquoi ce geste")
    ap.add_argument("--domaine", default=os.environ.get("ROS_DOMAIN_ID", "28"))
    ap.add_argument("--journal", default=str(DEFAUT_JOURNAL))
    ap.add_argument("--dry-run", action="store_true", help="contrôles seulement, aucun envoi")
    args = ap.parse_args(argv)

    if not args.justification:
        print("REFUS : --justification est obligatoire pour un déplacement", file=sys.stderr)
        return 2
    if str(args.domaine) == "28" and args.vz == 0.0 and args.vx == 0.0:
        print("REFUS : consigne nulle", file=sys.stderr)
        return 3

    from bridge_mcp.ros_layer import RosInvalid, RosUnavailable, RosLayer

    couche = RosLayer(domain_id=str(args.domaine), timeout=30.0)
    if args.dry_run:
        # mêmes bornes que la primitive, sans rien envoyer : le validateur de ros_layer est le
        # seul juge du refus, on ne le duplique pas ici.
        print("contrôles : vx %+.3f m/s, vz %+.3f rad/s, durée %.2f s, domaine %s"
              % (args.vx, args.vz, args.dur, args.domaine))
        bornes_ok = (abs(args.vx) <= 0.06 and abs(args.vz) <= 0.25 and 0.2 <= args.dur <= 3.0
                     and (args.vx or args.vz))
        print("bornes :", "conformes" if bornes_ok else "HORS BORNES (refus attendu)")
        return 0 if bornes_ok else 3

    try:
        res = couche.move_base(args.vx, args.vz, args.dur)
    except RosInvalid as exc:
        print(f"REFUS : {exc}", file=sys.stderr)
        return 3
    except RosUnavailable as exc:
        print(f"COUCHE ROS INDISPONIBLE : {exc}", file=sys.stderr)
        return 4

    journal = Path(args.journal)
    journal.parent.mkdir(parents=True, exist_ok=True)
    nouveau = not journal.exists()
    with journal.open("a", newline="") as flux:
        w = csv.writer(flux)
        if nouveau:
            w.writerow(["horodatage", "domaine", "vx_m_s", "vz_rad_s", "duree_s", "messages",
                        "justification"])
        w.writerow([time.strftime("%Y-%m-%dT%H:%M:%S"), args.domaine, res["linear_x_m_s"],
                    res["angular_z_rad_s"], res["duration_s"], res["messages"],
                    args.justification])
    print("exécuté : vx %+.3f m/s, vz %+.3f rad/s, %.2f s, %d messages, arrêt sur zéro"
          % (res["linear_x_m_s"], res["angular_z_rad_s"], res["duration_s"], res["messages"]))
    print("journal :", journal)
    return 0


if __name__ == "__main__":
    sys.exit(main())
