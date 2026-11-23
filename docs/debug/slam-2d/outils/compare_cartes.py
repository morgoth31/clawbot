#!/usr/bin/env python3
"""Compare N cartes .pgm sur les indicateurs qui disent si une carte est propre.

    outils/compare_cartes.py carte1.pgm carte2.pgm ...

Colonnes : cadre, cellules connues, occupées, occupées **isolées** (aucune occupée parmi les huit
voisines), part d'isolées, et md5. C'est l'indicateur secondaire du dossier, mais c'est le seul qui
juge le livrable : une carte propre a peu de cellules isolées et une part connue élevée.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np


def lire(pgm: Path):
    brut = pgm.read_bytes()
    entete = brut.split(b"\n", 3)
    largeur, hauteur = (int(x) for x in entete[1].split())
    pixels = np.frombuffer(entete[3], dtype=np.uint8)[:largeur * hauteur]
    return pixels.reshape(hauteur, largeur), largeur, hauteur


def mesures(pgm: Path) -> dict:
    grille, largeur, hauteur = lire(pgm)
    connues = int((grille != 205).sum())
    # PGM écrit par le pont : 0 = occupé, 205 = inconnu, 255 = libre (map_server trinary).
    # Seuils du .yaml : occupé < 0,196x255 = 50 ; libre > 0,65x255 = 166.
    occupees = (grille <= 50) & (grille != 205)
    voisins = np.zeros((hauteur, largeur), dtype=np.uint8)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            ys = slice(max(0, dy), hauteur + min(0, dy))
            xs = slice(max(0, dx), largeur + min(0, dx))
            yd = slice(max(0, -dy), hauteur + min(0, -dy))
            xd = slice(max(0, -dx), largeur + min(0, -dx))
            voisins[ys, xs] += occupees[yd, xd]
    n_occ = int(occupees.sum())
    n_iso = int((occupees & (voisins == 0)).sum())
    return {"carte": pgm.name, "cadre": "%dx%d" % (largeur, hauteur),
            "connues": connues, "occupees": n_occ, "isolees": n_iso,
            "part_isolees": (100.0 * n_iso / n_occ) if n_occ else None,
            "md5": hashlib.md5(pgm.read_bytes()).hexdigest()[:12]}


def main(chemins: list[str]) -> int:
    print("| carte | cadre | connues | occupées | isolées | part | md5 |")
    print("|---|---|---|---|---|---|---|")
    for c in chemins:
        p = Path(c)
        if not p.is_file():
            print("absent :", p, file=sys.stderr)
            continue
        m = mesures(p)
        print("| %s | %s | %d | %d | %d | %s | `%s` |" % (
            m["carte"], m["cadre"], m["connues"], m["occupees"], m["isolees"],
            ("%.2f %%" % m["part_isolees"]) if m["part_isolees"] is not None else "—", m["md5"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) if len(sys.argv) > 1 else 2)
