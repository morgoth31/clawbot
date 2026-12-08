#!/usr/bin/env python3
"""Sauvegarde la carte SLAM sans arreter le noeud, et verifie ce qu'elle a ecrit.

Usage :
  ROS_DOMAIN_ID=28 /usr/bin/python3 scripts/sauver_carte.py \
      --nom maison_20261208 --attendu maps/maison_20261208.metriques.json

Le fichier .posegraph/.data est produit par le service /slam_toolbox/serialize_map ;
l'occupancy grid par nav2_map_server/map_saver_cli. Les deux sont verifies (existence,
taille) : map_saver_cli a deja rendu un succes silencieux sans ecrire de fichier.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import yaml

SUFFIXES = (".posegraph", ".data", ".pgm", ".yaml")
TOLERANCE_CELLULES = 1
TOLERANCE_ORIGINE_M = 0.01


def lire_pgm(chemin: Path) -> tuple[int, int, np.ndarray]:
    """Lit un PGM binaire (P5) et rend (hauteur, largeur, valeurs)."""
    with Path(chemin).open("rb") as flux:
        magic = flux.readline().strip()
        ligne = flux.readline()
        while ligne.startswith(b"#"):
            ligne = flux.readline()
        largeur, hauteur = map(int, ligne.split())
        flux.readline()  # maxval
        donnees = np.frombuffer(flux.read(), dtype=np.uint8)
    if magic != b"P5":
        raise RuntimeError(f"{chemin} : format PGM binaire attendu, recu {magic!r}")
    if donnees.size != largeur * hauteur:
        raise RuntimeError(
            f"{chemin} : {donnees.size} octets pour {largeur}x{hauteur} cellules")
    return hauteur, largeur, donnees.reshape(hauteur, largeur)


def metriques(pgm_path: Path, yaml_path: Path) -> dict:
    """Comptes de la grille sauvegardee, comparables a la carte en memoire."""
    meta = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8"))
    hauteur, largeur, grille = lire_pgm(pgm_path)
    occupees = grille <= 50
    libres = grille >= 250
    connues = occupees | libres
    rembourre = np.pad(occupees.astype(np.uint8), 1)
    from numpy.lib.stride_tricks import sliding_window_view
    voisins = (sliding_window_view(rembourre, (3, 3)).sum(axis=(2, 3))
               - occupees.astype(np.uint8))
    origine = meta.get("origin", [0.0, 0.0, 0.0])
    return {
        "largeur": int(largeur),
        "hauteur": int(hauteur),
        "resolution": float(meta.get("resolution", 0.0)),
        "origin": [float(origine[0]), float(origine[1])],
        "connues": int(connues.sum()),
        "libres": int(libres.sum()),
        "occupees": int(occupees.sum()),
        "isolees": int(((voisins == 0) & occupees).sum()),
    }


def comparer(attendu: dict, obtenu: dict,
             tolerance: int = TOLERANCE_CELLULES) -> list[str]:
    """Rend la liste des ecarts ; vide si la carte est identique a une cellule pres."""
    ecarts = []
    for cle in ("largeur", "hauteur"):
        if cle in attendu and attendu[cle] != obtenu.get(cle):
            ecarts.append(f"{cle}: attendu {attendu[cle]}, obtenu {obtenu.get(cle)}")
    for cle in ("connues", "libres", "occupees", "isolees"):
        if cle in attendu:
            delta = abs(int(attendu[cle]) - int(obtenu.get(cle, 0)))
            if delta > tolerance:
                ecarts.append(
                    f"{cle}: attendu {attendu[cle]}, obtenu {obtenu.get(cle)} (ecart {delta})")
    if "origin" in attendu:
        for i, (reference, valeur) in enumerate(zip(attendu["origin"],
                                                    obtenu.get("origin", [0.0, 0.0]))):
            if abs(float(reference) - float(valeur)) > TOLERANCE_ORIGINE_M:
                ecarts.append(
                    f"origin[{i}]: attendu {reference}, obtenu {valeur}")
    return ecarts


def verifier_fichiers(base: Path) -> None:
    """Refuse de conclure si un des quatre fichiers manque ou est vide."""
    manquants = []
    for suffixe in SUFFIXES:
        chemin = Path(f"{base}{suffixe}")
        if not chemin.is_file() or chemin.stat().st_size == 0:
            manquants.append(str(chemin))
    if manquants:
        raise RuntimeError("sauvegarde incomplete, fichiers absents ou vides : "
                           + ", ".join(manquants))


def rotation_backups(racine: Path, garder: int) -> list[str]:
    """Supprime les sauvegardes datees au-dela des `garder` plus recentes."""
    racine = Path(racine)
    if not racine.is_dir() or garder < 1:
        return []
    dates = sorted(p for p in racine.iterdir()
                   if p.is_dir() and len(p.name) == 10
                   and p.name[4] == "-" and p.name[7] == "-")
    retirees = dates[:-garder]
    for dossier in retirees:
        shutil.rmtree(dossier)
    return [dossier.name for dossier in retirees]


def _executer(commande: list[str], timeout: float) -> str:
    resultat = subprocess.run(commande, capture_output=True, text=True,
                              timeout=timeout, check=False)
    if resultat.returncode != 0:
        raise RuntimeError(
            f"commande en echec ({resultat.returncode}) : {' '.join(commande)}\n"
            f"{resultat.stdout}\n{resultat.stderr}")
    return resultat.stdout + resultat.stderr


def sauver(nom: str, dossier: Path, backup_racine: Path, garder: int = 5,
           attendu: dict | None = None) -> dict:
    """Serialise, exporte, verifie, compare et copie la carte. SLAM reste en service."""
    jour = date.today().isoformat()
    backup = Path(backup_racine) / jour
    backup.mkdir(parents=True, exist_ok=True)
    base_backup = backup / nom

    sortie = _executer(
        ["ros2", "service", "call", "/slam_toolbox/serialize_map",
         "slam_toolbox/srv/SerializePoseGraph",
         f"{{filename: '{base_backup}'}}"],
        timeout=60.0)
    if "result=0" not in sortie:
        raise RuntimeError(f"serialisation refusee par slam_toolbox :\n{sortie}")

    _executer(
        ["ros2", "run", "nav2_map_server", "map_saver_cli", "-f", str(base_backup),
         "--ros-args", "-p", "save_map_timeout:=30.0",
         "-p", "map_subscribe_transient_local:=true"],
        timeout=90.0)

    verifier_fichiers(base_backup)
    obtenu = metriques(base_backup.with_suffix(".pgm"),
                       base_backup.with_suffix(".yaml"))
    if attendu is not None:
        ecarts = comparer(attendu, obtenu)
        if ecarts:
            raise RuntimeError("la carte sauvegardee differe de la reference : "
                               + " ; ".join(ecarts))

    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    for suffixe in SUFFIXES:
        shutil.copy2(f"{base_backup}{suffixe}", dossier / f"{nom}{suffixe}")

    retirees = rotation_backups(Path(backup_racine), garder)
    return {
        "nom": nom,
        "backup": str(backup),
        "dossier": str(dossier),
        "metriques": obtenu,
        "retirees": retirees,
    }


def _arguments(argv: list[str] | None = None) -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--nom", default=f"maison_{date.today():%Y%m%d}")
    analyseur.add_argument("--dossier", type=Path,
                           default=Path(__file__).resolve().parents[1] / "maps")
    analyseur.add_argument("--backup-racine", type=Path,
                           default=Path.home() / "clawbot_maps")
    analyseur.add_argument("--garder", type=int, default=5)
    analyseur.add_argument("--attendu", type=Path, default=None)
    return analyseur.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = _arguments(argv)
    attendu = None
    if arguments.attendu is not None:
        attendu = json.loads(arguments.attendu.read_text(encoding="utf-8"))
    try:
        resultat = sauver(arguments.nom, arguments.dossier,
                          arguments.backup_racine, arguments.garder, attendu)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"ECHEC sauvegarde : {exc}", file=sys.stderr)
        return 2
    print(json.dumps(resultat, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
