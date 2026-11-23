#!/usr/bin/env python3
"""Petit parcours de cartographie : on roule, le SLAM de production construit la carte, on la juge.

Ce que les séances précédentes ne faisaient pas : elles mesuraient les scans contre les poses
(G1), jamais la **carte** que `slam_toolbox` en tire. Or c'est la carte qui est le livrable.

    outils/parcours_carto.py --sortie <dossier> --domaine 28 [--cote 4]

Déroulé : une boucle grossière (avant + quart de tour, quatre fois), puis un balayage lent, puis
sauvegarde par le service `/slam_toolbox/save_map` (le `map_saver_cli` peut échouer sans un mot) et
mesure de la grille : cellules connues, occupées, occupées isolées, part connue.

La comparaison se fait contre la carte de référence du 2026-11-23 : 167 × 210 cellules,
14 351 connues, 3 480 occupées, 44 isolées (1,30 %).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[4]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

REFERENCE = {"largeur": 167, "hauteur": 210, "connues": 14351, "occupees": 3480,
             "isolees": 44, "part_isolees": 1.30, "md5": "57189579896e0e895c40a4c9fd2f7097"}


def plan(cote: float) -> list[tuple[float, float, float, str]]:
    """Boucle grossière : quatre côtés, chacun suivi d'un quart de tour."""
    g = []
    for cote_i in range(4):
        g.append((0.055, 0.0, cote, "côté %d" % (cote_i + 1)))
        g.append((0.0, 0.78, 2.0, "quart de tour %d" % (cote_i + 1)))
    g.append((0.0, 0.20, 3.0, "balayage lent"))
    g.append((0.0, 0.78, 2.0, "demi-tour rapide"))
    return g


def mesurer(pgm: Path) -> dict:
    brut = pgm.read_bytes()
    # entête P5 : magic, largeur hauteur, maxval
    parties = brut.split(b"\n", 3)
    largeur, hauteur = (int(x) for x in parties[1].split())
    pixels = parties[3]
    connues = occupees = isolees = 0
    for y in range(hauteur):
        ligne = pixels[y * largeur:(y + 1) * largeur]
        for x in range(largeur):
            v = ligne[x]
            if v == 205:
                continue
            connues += 1
            if v >= 130:                     # occupé (seuil trinary du .yaml)
                occupees += 1
                voisins = 0
                for dy in (-1, 0, 1):
                    yy = y + dy
                    if not 0 <= yy < hauteur:
                        continue
                    l2 = pixels[yy * largeur:(yy + 1) * largeur]
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        xx = x + dx
                        if 0 <= xx < largeur and l2[xx] >= 130:
                            voisins += 1
                if voisins == 0:
                    isolees += 1
    return {"largeur": largeur, "hauteur": hauteur, "connues": connues, "occupees": occupees,
            "isolees": isolees,
            "part_isolees": (100.0 * isolees / occupees) if occupees else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--domaine", default="28")
    ap.add_argument("--cote", type=float, default=4.0, help="durée d'un côté, s")
    ap.add_argument("--pause", type=float, default=1.5)
    args = ap.parse_args()

    from bridge_mcp.ros_layer import RosLayer

    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    couche = RosLayer(domain_id=args.domaine, timeout=40.0)

    print("parcours : boucle de 4 côtés + balayages (SLAM de production en mode cartographie)")
    for i, (vx, wz, duree, libelle) in enumerate(plan(args.cote), 1):
        print("  %2d  %-18s vx %.3f wz %.3f  %.1f s" % (i, libelle, vx, wz, duree))
        try:
            couche.move_base(vx, wz, duree)
        except Exception as exc:                        # noqa: BLE001
            print("      REFUS :", exc)
        time.sleep(args.pause)

    base = sortie / "carte"
    print("sauvegarde de la carte…")
    cmd = ("source /opt/ros/humble/setup.bash >/dev/null 2>&1 && ros2 service call "
           "/slam_toolbox/save_map slam_toolbox/srv/SaveMap \"{name: {data: '%s'}}\"" % base)
    out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=90,
                         env={**__import__("os").environ, "ROS_DOMAIN_ID": args.domaine})
    print("  service :", out.stdout.strip()[-120:] or out.stderr.strip()[-120:])

    pgm = base.with_suffix(".pgm")
    if not pgm.is_file() or pgm.stat().st_size < 1000:
        print("REFUS : la carte n'a pas été écrite (le service rend parfois « Destroying » sans "
              "rien écrire)", file=sys.stderr)
        return 2
    mesures = mesurer(pgm)
    mesures["md5"] = __import__("hashlib").md5(pgm.read_bytes()).hexdigest()
    mesures["taille_octets"] = pgm.stat().st_size
    (sortie / "carte.json").write_text(json.dumps(
        {"mesures": mesures, "reference": REFERENCE}, indent=1), encoding="utf-8")

    lignes = ["# Parcours de cartographie — mesures de la grille", "",
              "| grandeur | cette carte | référence 2026-11-23 |", "|---|---|---|"]
    for cle in ("largeur", "hauteur", "connues", "occupees", "isolees", "part_isolees"):
        v = mesures[cle]
        r = REFERENCE.get(cle)
        lignes.append("| %s | %s | %s |" % (cle, ("%.2f" % v) if isinstance(v, float) else v,
                                            ("%.2f" % r) if isinstance(r, float) else r))
    lignes += ["", "md5 : `%s` (%d octets)" % (mesures["md5"], mesures["taille_octets"]),
               "", "La référence est la carte du banc déterministe (trois passes, md5 identique)."]
    (sortie / "rapport.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    print("\n".join(lignes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
