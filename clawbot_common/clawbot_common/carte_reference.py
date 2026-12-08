"""Parametres SLAM et nom de la carte de reference.

P15b a retire le rechargement automatique du graphe : le module ne fait plus que
fournir les parametres valides du noeud et le nom de la carte versionnee. Le
graphe serialise vit sous /var/lib/clawbot/maps/, hors depot.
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
    """Lit config/carte_reference.yaml et exige le nom de la carte."""
    chemin = Path(racine) / CONFIG
    try:
        contenu = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"reference de carte absente : {chemin}") from exc
    if not contenu.get("carte"):
        raise ValueError(f"{chemin} : champ 'carte' obligatoire")
    return contenu


def construire_parametres(racine: Path) -> dict:
    """Parametres de slam_toolbox, sans aucune cle de rechargement de graphe.

    Une carte serialisee peut exister sous /var/lib/clawbot/maps/ : elle n'est
    volontairement pas chargee (P15b, dossier du 2026-12-08).
    """
    charger_reference(racine)
    return dict(PARAMS_SLAM)
