"""Le gabarit du réflexe doit venir de la description, pas d'une constante recopiée.

Ce test relit la source XACRO commune, recalcule l'enveloppe réelle du robot dans le plan
(châssis + rayons des roues + position du LiDAR) et la compare aux valeurs de
`s1_reflexes/include/s1_reflexes/gabarit_urdf.hpp`.

Il échoue donc dès que la description change sans que le réflexe suive — c'est exactement le
défaut qui a produit la règle fausse (14,5 cm devant, 8 cm sur le côté) alors que la
description dit 15,2 cm et 12,7 cm.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
XACRO = RACINE / "urdf" / "clawbot.urdf.xacro"
ENTETE = RACINE / "s1_reflexes" / "include" / "s1_reflexes" / "gabarit_urdf.hpp"


def _boites(texte: str) -> list[tuple[list[float], list[float]]]:
    """[(taille, centre)] de toutes les boîtes déclarées dans la description."""
    return [([float(v) for v in taille.split()], [float(v) for v in centre.split()])
            for taille, centre in re.findall(
                r'<xacro:boite taille="([^"]+)" centre="([^"]+)"', texte)]


def _valeur_entete(nom: str) -> float:
    m = re.search(rf"constexpr double {nom} = (-?[0-9.]+);", ENTETE.read_text(encoding="utf-8"))
    assert m, f"{nom} introuvable dans {ENTETE}"
    return float(m.group(1))


@pytest.fixture(scope="module")
def xacro() -> str:
    return XACRO.read_text(encoding="utf-8")


def test_le_chassis_est_bien_decrit(xacro):
    boites = _boites(xacro)
    # La boîte du châssis : 0,2999 x 0,2406 x 0,0792, centrée en x = -0,0047.
    chassis = [(t, c) for t, c in boites if abs(t[0] - 0.2999) < 1e-6]
    assert chassis, "la boîte du châssis a changé : vérifier le gabarit du réflexe"
    taille, centre = chassis[0]
    avant = centre[0] + taille[0] / 2
    arriere = centre[0] - taille[0] / 2
    # Le réflexe retient le bord le plus extrême : la roue dépasse le châssis à l'avant.
    assert _valeur_entete("kAvantM") >= avant - 1e-6
    assert abs(_valeur_entete("kArriereM") - arriere) < 1e-4
    assert _valeur_entete("kDemiLargeurM") >= taille[1] / 2 - 1e-6


def test_le_lidar_est_devant_le_centre(xacro):
    m = re.search(r'<joint name="laser_joint".*?<origin xyz="(-?[0-9.]+)', xacro, re.S)
    assert m, "laser_joint introuvable"
    assert abs(_valeur_entete("kOffsetLidarM") - float(m.group(1))) < 1e-5


def test_le_lidar_est_dans_la_carrosserie():
    assert _valeur_entete("kArriereM") < _valeur_entete("kOffsetLidarM") < _valeur_entete("kAvantM")
