"""SLAM redemarre sur une grille neuve : aucune configuration ne doit recharger un graphe.

P15b separe la carte de reference (fichiers .pgm/.yaml) du graphe serialise. Le graphe
reste archive pour l'enquete, mais slam_toolbox ne le charge plus au demarrage.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

RACINE = Path(__file__).resolve().parents[1]
CHEMIN_MODULE = RACINE / "clawbot_common" / "clawbot_common" / "carte_reference.py"
_spec = importlib.util.spec_from_file_location("carte_reference_p15b", CHEMIN_MODULE)
carte_reference = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(carte_reference)

UNITES = RACINE / "services" / "clawbot-slam.service"
CONFIG = RACINE / "config" / "carte_reference.yaml"


def _racine_avec_graphe(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "maps").mkdir()
    (tmp_path / "config" / "carte_reference.yaml").write_text(
        "carte: maison_20261208\nposegraph: maison_20261208\n"
        "mode: localization\npose_initiale: [0.055, 0.011, 0.976]\n",
        encoding="utf-8",
    )
    (tmp_path / "maps" / "maison_20261208.posegraph").write_bytes(b"graphe")
    return tmp_path


@pytest.mark.req("REQ-OPS-059")
def test_aucun_parametre_de_rechargement_meme_si_le_graphe_existe(tmp_path):
    params = carte_reference.construire_parametres(_racine_avec_graphe(tmp_path))
    for cle in ("map_file_name", "map_start_pose", "map_start_at_dock"):
        assert cle not in params, f"{cle} rechargerait le graphe"
    assert params["mode"] == "mapping"


@pytest.mark.req("REQ-OPS-059")
def test_le_fichier_de_reference_ne_porte_aucune_cle_de_rechargement():
    reference = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    for cle in ("posegraph", "mode", "pose_initiale", "map_start_at_dock"):
        assert cle not in reference, f"{cle} est encore dans {CONFIG}"


@pytest.mark.req("REQ-OPS-059")
def test_l_unite_passe_par_le_launch_file_et_le_mode_reste_mapping():
    texte = UNITES.read_text(encoding="utf-8")
    assert "slam_mapping.launch.py" in texte
    params = carte_reference.construire_parametres(RACINE)
    assert params["mode"] == "mapping"
    assert params["map_frame"] == "map"
    assert params["base_frame"] == "base_link"
    assert params["odom_frame"] == "odom"
