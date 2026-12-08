"""Le demarrage de SLAM recharge la carte serialisee si elle existe, sinon demarre vide.

La configuration de reference est versionnee ; le fichier .posegraph peut manquer sur une
premiere mise en service, et ce cas ne doit pas empecher SLAM de demarrer.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

RACINE = Path(__file__).resolve().parents[1]
# Import direct du fichier : dans la suite complète, `clawbot_common` peut déjà être
# chargé depuis l'overlay installé, qui ne contient pas encore ce module.
CHEMIN_MODULE = RACINE / "clawbot_common" / "clawbot_common" / "carte_reference.py"
_spec = importlib.util.spec_from_file_location("carte_reference_p15", CHEMIN_MODULE)
carte_reference = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(carte_reference)
construire_parametres = carte_reference.construire_parametres

UNITES = RACINE / "services" / "clawbot-slam.service"


def _racine(tmp_path: Path, posegraph: bool,
            pose: str = "mode: localization\npose_initiale: [0.055, 0.011, 0.976]\n") -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "maps").mkdir()
    (tmp_path / "config" / "carte_reference.yaml").write_text(
        "carte: maison_20261208\nposegraph: maison_20261208\n" + pose,
        encoding="utf-8",
    )
    if posegraph:
        (tmp_path / "maps" / "maison_20261208.posegraph").write_bytes(b"graphe")
    return tmp_path


@pytest.mark.req("REQ-OPS-059")
def test_charge_la_carte_serialisee_quand_elle_existe(tmp_path):
    racine = _racine(tmp_path, posegraph=True)
    params = construire_parametres(racine)
    assert params["map_file_name"] == str(racine / "maps" / "maison_20261208")
    assert params["mode"] == "localization"
    assert params["map_start_pose"] == pytest.approx([0.055, 0.011, 0.976])


@pytest.mark.req("REQ-OPS-059")
def test_refuse_un_graphe_sans_pose_initiale(tmp_path):
    racine = _racine(tmp_path, posegraph=True, pose="")
    with pytest.raises(ValueError, match="pose_initiale"):
        construire_parametres(racine)


@pytest.mark.req("REQ-OPS-059")
def test_demarre_sans_carte_quand_le_fichier_est_absent(tmp_path):
    racine = _racine(tmp_path, posegraph=False)
    params = construire_parametres(racine)
    assert "map_file_name" not in params
    assert params["mode"] == "mapping"


@pytest.mark.req("REQ-OPS-059")
def test_les_parametres_valides_du_robot_ne_changent_pas(tmp_path):
    params = construire_parametres(_racine(tmp_path, posegraph=True))
    assert params["base_frame"] == "base_link"
    assert params["odom_frame"] == "odom"
    assert params["map_frame"] == "map"
    assert params["scan_topic"] == "/scan"
    assert params["mode"] == "localization"
    assert params["resolution"] == pytest.approx(0.05)
    assert params["map_update_interval"] == pytest.approx(2.0)
    assert params["minimum_travel_distance"] == pytest.approx(0.05)


@pytest.mark.req("REQ-OPS-059")
def test_l_unite_lance_le_fichier_de_lancement_conditionnel():
    texte = UNITES.read_text(encoding="utf-8")
    assert "slam_mapping.launch.py" in texte
    assert "async_slam_toolbox_node" not in texte, (
        "l'unite doit passer par le launch file qui decide du chargement de la carte"
    )
    # La carte de reference est versionnee et lisible par le launch file.
    meta = yaml.safe_load((RACINE / "config" / "carte_reference.yaml").read_text(encoding="utf-8"))
    assert meta["posegraph"] == "maison_20261208"
