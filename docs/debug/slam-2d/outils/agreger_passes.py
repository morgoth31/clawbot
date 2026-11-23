#!/usr/bin/env python3
"""Agrège plusieurs passes d'une même séance : médiane et écart min-max par régime.

La règle de méthode est explicite : au moins trois passes par variante, et on publie la médiane et
l'écart min-max, jamais une passe unique. Ce script ne calcule rien de nouveau — il relit les
`rapport.json` produits par `seance_sol.py --analyser` et présente la dispersion.

    outils/agreger_passes.py <dossier_passe1> <dossier_passe2> <dossier_passe3> ...
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

TRANCHES = ("arret", "w05", "w10", "w15", "w20", "w25")


def stat(valeurs):
    v = [x for x in valeurs if x is not None]
    if not v:
        return "—"
    if len(v) == 1:
        return "%.2f" % v[0]
    return "%.2f [%.2f–%.2f]" % (float(np.median(v)), float(min(v)), float(max(v)))


def main(dossiers: list[str]) -> int:
    passes = []
    for d in dossiers:
        f = Path(d) / "rapport.json"
        if not f.exists():
            print("absent :", f, file=sys.stderr)
            return 2
        passes.append(json.loads(f.read_text(encoding="utf-8")))
    print("%d passes : %s\n" % (len(passes), ", ".join(Path(d).name for d in dossiers)))

    print("G1 GLOBAL (droite figée), médiane [min–max] sur %d passes" % len(passes))
    murs = sorted(passes[0]["global_par_mur"])
    entete = "  %-4s " % "mur" + " ".join("%-16s" % t for t in TRANCHES)
    print(entete)
    for m in murs:
        print("  %-4s " % m + " ".join(
            "%-16s" % stat([p["global_par_mur"][m][t]["g1_cm"] for p in passes]) for t in TRANCHES))
    print("  %-4s " % "pool" + " ".join(
        "%-16s" % stat([p["global"][t]["g1_cm"] for p in passes]) for t in TRANCHES))

    print("\nG1 LOCAL (fenêtre 30 cm), médiane [min–max]")
    print(entete)
    for m in murs:
        print("  %-4s " % m + " ".join(
            "%-16s" % stat([p["local"][m][t]["median_cm"] for p in passes]) for t in TRANCHES))

    print("\nRapports arrêt -> 0,25 rad/s")
    for m in murs:
        r = []
        for p in passes:
            a = p["local"][m]["arret"]["median_cm"]
            b = p["local"][m]["w25"]["median_cm"]
            if a and b:
                r.append(b / a)
        print("  local  %-4s %s" % (m, "%.2f [%.2f–%.2f]" % (np.median(r), min(r), max(r)) if r else "—"))
    r = []
    for p in passes:
        a = p["global"]["arret"]["g1_cm"]
        b = p["global"]["w25"]["g1_cm"]
        if a and b:
            r.append(b / a)
    print("  global pool %s" % ("%.2f [%.2f–%.2f]" % (np.median(r), min(r), max(r)) if r else "—"))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
