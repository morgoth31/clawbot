#!/usr/bin/env python3
"""Séance J5 — petites translations, mélanges et rotations, commandées par la primitive bornée.

Chaque geste est annoncé, exécuté par `bridge_mcp.ros_layer.RosLayer.move_base` (REQ-MCP-008 :
|vx| <= 0,06 m/s, |wz| <= 0,25 rad/s, durée <= 3 s, rafale autolimitée puis Twist nul) et
consigné dans un CSV. Aucune publication directe : on ne construit pas de Twist ici.

    outils/seance_J5.py --sortie <dossier> [--dry-run]

`--dry-run` n'envoie rien : il imprime le plan. À utiliser avant toute séance réelle.
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

# (durée s, vx m/s, wz rad/s, libellé)
PLAN = [
    (1.0, 0.00, +0.25, "rotation sur place, sens 1"),
    (1.0, 0.00, -0.25, "rotation sur place, sens 2"),
    (1.0, +0.04, 0.00, "translation avant"),
    (1.0, -0.04, 0.00, "translation arrière"),
    (1.0, +0.04, +0.25, "mélange avant + sens 1"),
    (1.0, +0.04, -0.25, "mélange avant + sens 2"),
    (1.0, -0.04, +0.25, "mélange arrière + sens 1"),
    (1.0, -0.04, -0.25, "mélange arrière + sens 2"),
    (1.5, +0.06, +0.10, "avance rapide + dérive"),
    (1.5, 0.00, +0.10, "rotation lente"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pause", type=float, default=3.0, help="pause entre deux gestes (s)")
    args = ap.parse_args()

    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    journal = sortie / "gestes.csv"

    if args.dry_run:
        print("plan (aucun envoi) :")
        for duree, vx, wz, libelle in PLAN:
            print("  %4.1f s  vx %+0.2f  wz %+0.2f  %s" % (duree, vx, wz, libelle))
        return 0

    # import tardif : le dry-run ne demande pas le paquet du pont
    from bridge_mcp.ros_layer import RosLayer

    couche = RosLayer(domain_id="28", timeout=30)
    with journal.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["horodatage", "duree_s", "vx_m_s", "wz_rad_s", "libelle", "resultat"])
        for i, (duree, vx, wz, libelle) in enumerate(PLAN, 1):
            print("%2d/%d  %.1f s  vx %+0.2f  wz %+0.2f  %s" % (i, len(PLAN), duree, vx, wz, libelle))
            try:
                res = couche.move_base(vx, wz, duree)
                etat = "ok %d messages" % res["messages"]
            except Exception as exc:                    # noqa: BLE001 - la séance continue
                etat = "REFUS %s" % exc
            w.writerow([time.strftime("%Y-%m-%dT%H:%M:%S"), duree, vx, wz, libelle, etat])
            f.flush()
            print("      ->", etat)
            time.sleep(args.pause)
    print("journal :", journal)
    return 0


if __name__ == "__main__":
    sys.exit(main())
