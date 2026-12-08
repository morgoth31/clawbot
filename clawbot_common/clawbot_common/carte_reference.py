"""Reference de carte partagee par SLAM, Nav2 et l'outil de sauvegarde.

Le module ne depend pas de ROS : il lit la configuration versionnee et decide si
la carte serialisee existe. Les tests l'importent directement.
"""
from __future__ import annotations

from pathlib import Path

import yaml

CONFIG = Path("config") / "carte_reference.yaml"
DOSSIER_CARTES = Path("maps")

# Parametres valides sur le robot (bilan 2026-12-08, lus sur le noeud). Ils sont
# repris ici pour que le launch file ne puisse pas les faire deriver en silence.
PARAMS_SLAM = {
    "base_frame": "base_link",
    "odom_frame": "odom",
    "map_frame": "map",
    "scan_topic": "/scan",
    "mode": "mapping",
    "use_sim_time": False,
    "resolution": 0.05,
    "minimum_travel_distance": 0.05,
    "minimum_travel_heading": 0.05,
    "minimum_time_interval": 0.1,
    "correlation_search_space_dimension": 0.8,
    "min_laser_range": 0.15,
    "max_laser_range": 8.0,
    "map_update_interval": 2.0,
}


def charger_reference(racine: Path) -> dict:
    """Lit config/carte_reference.yaml et refuse une reference incomplete."""
    chemin = Path(racine) / CONFIG
    try:
        contenu = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"reference de carte absente : {chemin}") from exc
    for cle in ("carte", "posegraph"):
        if not contenu.get(cle):
            raise ValueError(f"{chemin} : champ '{cle}' obligatoire")
    return contenu


def construire_parametres(racine: Path) -> dict:
    """Parametres de slam_toolbox, avec la carte serialisee si elle existe.

    Une premiere mise en service n'a pas de .posegraph : SLAM doit alors demarrer
    sur une grille vide, sans erreur.
    """
    racine = Path(racine)
    reference = charger_reference(racine)
    parametres: dict = dict(PARAMS_SLAM)
    posegraph = racine / DOSSIER_CARTES / f"{reference['posegraph']}.posegraph"
    if posegraph.is_file():
        parametres["map_file_name"] = str(posegraph.with_suffix(""))
        # En mapping, le premier scan est replace dans le graphe et le matcher derive
        # (169 x 187 mesure le 2026-12-08) ; en localization, la grille chargee reste
        # celle du .posegraph (169 x 87).
        mode = reference.get("mode", "localization")
        if mode not in ("mapping", "localization"):
            raise ValueError(f"mode inconnu : {mode!r}")
        parametres["mode"] = mode
        pose = reference.get("pose_initiale")
        if pose:
            if len(pose) != 3:
                raise ValueError("pose_initiale doit contenir [x, y, yaw]")
            # slam_toolbox attend map -> odom, pas la pose du robot dans map.
            parametres["map_start_pose"] = [float(valeur) for valeur in pose]
        elif reference.get("map_start_at_dock") is True:
            parametres["map_start_at_dock"] = True
        else:
            raise ValueError(
                f"{posegraph} existe mais ni pose_initiale ni map_start_at_dock : "
                "slam_toolbox refuserait de charger le graphe")
    return parametres
