"""Saisie : la cible visée est celle du bras ACTUEL, et la preuve est la balle qui monte."""
import importlib.util
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rclpy")
pytest.importorskip("clawbot_executive.saisie")
from clawbot_executive.saisie import directe, planifier  # noqa: E402

RACINE = Path(__file__).resolve().parents[1]
_s = importlib.util.spec_from_file_location("scenario_pince",
                                            RACINE / "scripts" / "scenario_pince.py")
P = importlib.util.module_from_spec(_s)
_s.loader.exec_module(P)


@pytest.mark.parametrize("x,y", P.POSITIONS)
def test_chaque_position_d_essai_est_atteignable_avec_cinq_axes(x, y):
    cible = P.dans_la_base((x, y, P.TABLE_Z_M + P.DIAMETRE_M / 2), (0, 0, 0), 0.0)
    plan, motif = planifier(cible, P.DIAMETRE_M, P.TABLE_Z_M - P.BASE_Z_M)
    assert plan is not None, motif
    assert all(len(q) == 5 == len(P.AXES) for q in (plan.approche, plan.saisie, plan.levee))
    vise = directe(plan.saisie, 0.0)
    assert math.dist(vise[:3], cible) < 0.03


def test_la_table_du_monde_est_celle_du_scenario():
    table = ET.parse(RACINE / "worlds" / "pince.sdf").find(".//model[@name='table']")
    z = float(table.findtext("pose").split()[2])
    hauteur = float(table.findtext(".//collision//size").split()[2])
    assert z + hauteur / 2 == pytest.approx(P.TABLE_Z_M)


def test_repere_de_la_base():
    assert P.dans_la_base((1.0, 1.3, 0.14), (1.0, 1.0, 0.0), math.pi / 2) == pytest.approx(
        (0.3, 0.0, 0.14 - P.BASE_Z_M))


def test_une_balle_qui_retombe_n_est_pas_tenue():
    assert P.tenue(0.14, 0.19, 0.19)
    assert not P.tenue(0.14, 0.19, 0.14)
    assert not P.tenue(0.14, 0.15, 0.15)


def test_lecture_de_pose_y_compris_en_notation_scientifique():
    assert P.lire_pose("[0.33 -1e-05 0.14]\n[0.0 -0.0 1.5]") == ((0.33, -1e-05, 0.14), 1.5)
    assert P.lire_pose("rien") is None


def test_la_balle_creee_est_un_sdf_valide():
    assert ET.fromstring(P.sdf_balle("b").split("?>", 1)[1]).find(".//radius").text == "0.02"
