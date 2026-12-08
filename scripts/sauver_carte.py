#!/usr/bin/env python3
"""Sauvegarde la carte SLAM sans arreter le noeud, et la range selon l'addendum A7.

Usage :
  ROS_DOMAIN_ID=28 /usr/bin/python3 scripts/sauver_carte.py --nom maison_20261208

Le fichier .posegraph/.data est produit par /slam_toolbox/serialize_map ; l'occupancy
grid par nav2_map_server/map_saver_cli. Les deux sont verifies (existence, taille) :
map_saver_cli a deja rendu un succes silencieux sans ecrire de fichier.

Rangement :
  /var/lib/clawbot/maps/<nom>/map.posegraph, map.data, map.pgm, map.yaml, meta.json
  <depot>/<nom>.pgm et <nom>.yaml (seuls fichiers versionnes)

meta.json porte la date, la mission, les metriques et les deux poses au moment de la
sauvegarde : map -> base_link et odom -> base_link (elles different de la correction
SLAM, ne pas les confondre).
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import yaml

SUFFIXES = (".posegraph", ".data", ".pgm", ".yaml")
NOMS_A7 = {".posegraph": "map.posegraph", ".data": "map.data",
           ".pgm": "map.pgm", ".yaml": "map.yaml"}
TOLERANCE_CELLULES = 1
TOLERANCE_ORIGINE_M = 0.01
STOCKAGE_A7 = Path("/var/lib/clawbot/maps")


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


def _pose2d(transformation) -> list[float]:
    """x, y, lacet depuis un TransformStamped."""
    translation = transformation.transform.translation
    rotation = transformation.transform.rotation
    lacet = math.atan2(2.0 * (rotation.w * rotation.z + rotation.x * rotation.y),
                       1.0 - 2.0 * (rotation.y * rotation.y + rotation.z * rotation.z))
    return [float(translation.x), float(translation.y), float(lacet)]


def poses_actuelles(timeout_s: float = 8.0) -> dict:
    """Lit map -> base_link et odom -> base_link au moment de la sauvegarde."""
    import rclpy
    from rclpy.node import Node
    from tf2_ros import Buffer, TransformListener

    rclpy.init()
    noeud = Node("sauver_carte_tf")
    tampon = Buffer()
    TransformListener(tampon, noeud)
    fin = time.time() + timeout_s
    try:
        while time.time() < fin:
            rclpy.spin_once(noeud, timeout_sec=0.1)
            try:
                map_base = tampon.lookup_transform("map", "base_link",
                                                   rclpy.time.Time())
                odom_base = tampon.lookup_transform("odom", "base_link",
                                                    rclpy.time.Time())
                return {"map_base_link": _pose2d(map_base),
                        "odom_base_link": _pose2d(odom_base)}
            except Exception:  # TF pas encore disponible
                continue
        raise RuntimeError("TF map -> base_link ou odom -> base_link indisponible")
    finally:
        noeud.destroy_node()
        rclpy.shutdown()


def ranger_carte(source: Path, stockage: Path, depot: Path, nom: str,
                 mission: str = "", poses: dict | None = None) -> dict:
    """Range les quatre fichiers en A7, ecrit meta.json et copie pgm/yaml au depot."""
    source = Path(source)
    verifier_fichiers(source)
    if not poses or "map_base_link" not in poses or "odom_base_link" not in poses:
        raise ValueError("poses doit contenir map_base_link et odom_base_link")

    dossier = Path(stockage) / nom
    dossier.mkdir(parents=True, exist_ok=True)
    for suffixe in SUFFIXES:
        shutil.copy2(f"{source}{suffixe}", dossier / NOMS_A7[suffixe])

    # Le YAML doit nommer l'image presente dans son propre dossier, puis celle du depot.
    meta_carte = yaml.safe_load((dossier / "map.yaml").read_text(encoding="utf-8"))
    meta_carte["image"] = "map.pgm"
    (dossier / "map.yaml").write_text(
        yaml.safe_dump(meta_carte, sort_keys=False), encoding="utf-8")

    obtenu = metriques(dossier / "map.pgm", dossier / "map.yaml")
    meta = {
        "nom": nom,
        "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "mission": mission,
        "poses": {
            "map_base_link": [float(v) for v in poses["map_base_link"]],
            "odom_base_link": [float(v) for v in poses["odom_base_link"]],
        },
        "metriques": obtenu,
    }
    (dossier / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    depot = Path(depot)
    depot.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dossier / "map.pgm", depot / f"{nom}.pgm")
    meta_carte["image"] = f"{nom}.pgm"
    (depot / f"{nom}.yaml").write_text(
        yaml.safe_dump(meta_carte, sort_keys=False), encoding="utf-8")
    return {"nom": nom, "stockage": str(dossier), "depot": str(depot),
            "metriques": obtenu, "meta": meta}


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


def rotation_cartes(racine: Path, garder: int) -> list[str]:
    """Ne garde que les `garder` cartes nommees les plus recentes (meta.json)."""
    racine = Path(racine)
    if not racine.is_dir() or garder < 1:
        return []
    cartes = []
    for dossier in racine.iterdir():
        meta = dossier / "meta.json"
        if dossier.is_dir() and meta.is_file():
            try:
                date = json.loads(meta.read_text(encoding="utf-8")).get("date", "")
            except (OSError, json.JSONDecodeError):
                date = ""
            cartes.append((date, dossier))
    cartes.sort(key=lambda element: element[0])
    retirees = [dossier for _, dossier in cartes[:-garder]]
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


def sauver(nom: str, depot: Path, stockage: Path = STOCKAGE_A7,
           mission: str = "", garder: int = 5,
           attendu: dict | None = None, poses: dict | None = None) -> dict:
    """Serialise, exporte, verifie, range en A7. SLAM reste en service."""
    stockage = Path(stockage)
    stockage.mkdir(parents=True, exist_ok=True)
    temporaire = Path(tempfile.mkdtemp(prefix=f".{nom}-", dir=stockage))
    base = temporaire / "map"
    try:
        sortie = _executer(
            ["ros2", "service", "call", "/slam_toolbox/serialize_map",
             "slam_toolbox/srv/SerializePoseGraph",
             f"{{filename: '{base}'}}"],
            timeout=60.0)
        if "result=0" not in sortie:
            raise RuntimeError(f"serialisation refusee par slam_toolbox :\n{sortie}")

        _executer(
            ["ros2", "run", "nav2_map_server", "map_saver_cli", "-f", str(base),
             "--ros-args", "-p", "save_map_timeout:=30.0",
             "-p", "map_subscribe_transient_local:=true"],
            timeout=90.0)

        verifier_fichiers(base)
        if attendu is not None:
            obtenu = metriques(base.with_suffix(".pgm"), base.with_suffix(".yaml"))
            ecarts = comparer(attendu, obtenu)
            if ecarts:
                raise RuntimeError("la carte sauvegardee differe de la reference : "
                                   + " ; ".join(ecarts))
        poses = poses or poses_actuelles()
        resultat = ranger_carte(base, stockage, depot, nom, mission, poses)
    finally:
        shutil.rmtree(temporaire, ignore_errors=True)

    resultat["retirees"] = rotation_cartes(stockage, garder)
    return resultat


def _triplet(texte: str) -> list[float]:
    valeurs = [float(valeur) for valeur in texte.replace(";", ",").split(",")]
    if len(valeurs) != 3:
        raise argparse.ArgumentTypeError("attendu : x,y,lacet")
    return valeurs


def _arguments(argv: list[str] | None = None) -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--nom", default=f"maison_{datetime.now():%Y%m%d}")
    analyseur.add_argument("--dossier", type=Path,
                           default=Path(__file__).resolve().parents[1] / "maps")
    analyseur.add_argument("--stockage", type=Path, default=STOCKAGE_A7)
    analyseur.add_argument("--mission", default="")
    analyseur.add_argument("--garder", type=int, default=5)
    analyseur.add_argument("--attendu", type=Path, default=None)
    analyseur.add_argument("--pose-map", type=_triplet, default=None,
                           help="map -> base_link, si TF n'est pas disponible")
    analyseur.add_argument("--pose-odom", type=_triplet, default=None,
                           help="odom -> base_link, si TF n'est pas disponible")
    return analyseur.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = _arguments(argv)
    attendu = None
    if arguments.attendu is not None:
        attendu = json.loads(arguments.attendu.read_text(encoding="utf-8"))
    poses = None
    if arguments.pose_map is not None and arguments.pose_odom is not None:
        poses = {"map_base_link": arguments.pose_map,
                 "odom_base_link": arguments.pose_odom}
    try:
        resultat = sauver(arguments.nom, arguments.dossier, arguments.stockage,
                          arguments.mission, arguments.garder, attendu, poses)
    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
        print(f"ECHEC sauvegarde : {exc}", file=sys.stderr)
        return 2
    print(json.dumps(resultat, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
