import importlib.util
import math
from pathlib import Path

import pytest
import yaml

pytest.importorskip("nav2_msgs")
RACINE = Path(__file__).resolve().parents[2]
_s = importlib.util.spec_from_file_location(
    "comparer", RACINE / "clawbot_sim" / "scripts" / "comparer_controleur.py")
C = importlib.util.module_from_spec(_s)
_s.loader.exec_module(C)


def test_le_mauvais_sens_est_detecte():
    but = C.but_absolu((0, 0, 0), 0.0, 0.6)
    assert but == pytest.approx((0, 0.6, 0))
    assert C.bon_sens((0, 0, 0), (0, 0.1, 0), but)
    assert not C.bon_sens((0, 0, 0), (0, -0.1, 0), but)


def test_gauche_suit_le_cap_du_robot():
    assert C.but_absolu((1, 1, math.pi / 2), 0.0, 0.5)[:2] == pytest.approx((0.5, 1.0))


def test_mppi_peut_glisser_sans_aller_plus_vite():
    m = yaml.safe_load((RACINE / "config" / "nav2_mppi.yaml").read_text())
    b = yaml.safe_load((RACINE / "config" / "nav2_clawbot.yaml").read_text())
    c = m["controller_server"]["ros__parameters"]
    assert c["FollowPath"]["motion_model"] == "Omni"
    assert c["min_y_velocity_threshold"] < 0.05, "sinon toute vitesse latérale compte pour nulle"
    assert m["velocity_smoother"]["ros__parameters"]["max_velocity"][1] > 0, "lisseur fermé en y"
    rpp = b["controller_server"]["ros__parameters"]["FollowPath"]["desired_linear_vel"]
    assert max(c["FollowPath"]["vx_max"], c["FollowPath"]["vy_max"]) <= rpp


def test_le_controleur_par_defaut_reste_celui_valide():
    texte = (RACINE / "launch" / "exploration.launch.py").read_text()
    assert '"controleur", default_value="rpp"' in texte
