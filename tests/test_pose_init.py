"""Remise à zéro de la pose : le calcul du quaternion et la pose publiée sur /set_pose.

Ce qui est vérifié ici est la partie qui se trompe silencieusement : le passage lacet ->
quaternion, l'écart angulaire ramené dans ]-pi, pi] (179° et -179° sont à 2°, pas à 358°), et la
covariance transmise au filtre. Le module n'importe rclpy qu'au moment de publier, donc ces
tests tournent sans ROS.
"""

import math
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "scripts"))

from pose_init import (  # noqa: E402
    COVARIANCE_LACET,
    COVARIANCE_POSITION,
    construire_pose,
    ecart_lacet_rad,
    lacet_depuis_quaternion,
    quaternion_depuis_lacet,
)


def test_quaternion_lacet_nul_est_identite():
    assert quaternion_depuis_lacet(0.0) == (0.0, 0.0, 0.0, 1.0)


def test_quaternion_demi_tour():
    qx, qy, qz, qw = quaternion_depuis_lacet(math.pi)
    assert qx == pytest.approx(0.0, abs=1e-12)
    assert qy == pytest.approx(0.0, abs=1e-12)
    assert qz == pytest.approx(1.0, abs=1e-12)
    assert qw == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("degres", [-170.0, -90.0, -1.0, 0.0, 1.0, 45.0, 90.0, 179.0])
def test_aller_retour_quaternion_lacet(degres):
    lacet = math.radians(degres)
    q = quaternion_depuis_lacet(lacet)
    assert lacet_depuis_quaternion(*q) == pytest.approx(lacet, abs=1e-9)


def test_ecart_lacet_ramene_autour_de_pi():
    # 179° et -179° sont distants de 2°, pas de 358°.
    ecart = math.degrees(ecart_lacet_rad(math.radians(-179.0), math.radians(179.0)))
    assert ecart == pytest.approx(2.0, abs=1e-9)


@pytest.mark.parametrize("a,b", [(0.0, 0.0), (10.0, -10.0), (180.0, -180.0), (-90.0, 90.0)])
def test_ecart_lacet_dans_les_bornes(a, b):
    ecart = ecart_lacet_rad(math.radians(a), math.radians(b))
    assert -math.pi < ecart <= math.pi


def test_pose_publiee_au_repos():
    pose = construire_pose(0.0, 0.0, 0.0)
    assert pose["cadre"] == "odom"
    assert pose["x"] == 0.0 and pose["y"] == 0.0 and pose["z"] == 0.0
    assert (pose["qx"], pose["qy"], pose["qz"], pose["qw"]) == (0.0, 0.0, 0.0, 1.0)
    assert len(pose["covariance"]) == 36


def test_covariance_est_diagonale_et_serree():
    pose = construire_pose(1.0, -2.0, math.pi / 4.0)
    covariance = pose["covariance"]
    attendue = [COVARIANCE_POSITION] * 3 + [COVARIANCE_LACET] * 3
    for i in range(6):
        assert covariance[i * 6 + i] == pytest.approx(attendue[i], abs=1e-15)
    hors_diagonale = [covariance[i] for i in range(36) if i % 7 != 0]
    assert hors_diagonale == [0.0] * 30


def test_pose_conserve_le_lacet_demande():
    pose = construire_pose(0.0, 0.0, math.radians(-30.0))
    lacet = lacet_depuis_quaternion(pose["qx"], pose["qy"], pose["qz"], pose["qw"])
    assert math.degrees(lacet) == pytest.approx(-30.0, abs=1e-9)


def test_pose_depuis_cadre_autre():
    assert construire_pose(0.0, 0.0, 0.0, cadre="map")["cadre"] == "map"
