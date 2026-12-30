# Copyright 2026 Clawbot
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Cinématique du bras : la consigne et la position doivent coïncider.

Le premier essai de saisie donnait 3 réussites sur 10 avec des mâchoires qui se refermaient
sur du vide. La cause n'était ni la pince ni le cube : la cinématique inverse et la
cinématique directe ne décrivaient pas le même bras (12 mm d'écart, puis 5 cm). Ce test
compare les deux — c'est le seul moyen de le voir sans lancer Gazebo.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

PARENT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "scenario_pince", PARENT / "scripts" / "scenario_pince.py")
pince = importlib.util.module_from_spec(_spec)
sys.modules["scenario_pince"] = pince
_spec.loader.exec_module(pince)


def cinematique_directe(q1: float, q2: float, q3: float) -> tuple[float, float, float]:
    """Position du milieu des mors pour des angles donnés, dans le repère base."""
    a2 = -q2
    a3 = a2 + pince.PHI_MORS - q3
    rayon = (pince.PORTEE_1_M * math.cos(a2) + pince.PORTEE_2_M * math.cos(a3))
    hauteur = (pince.EPAULE_Z + pince.PORTEE_1_M * math.sin(a2)
               + pince.PORTEE_2_M * math.sin(a3))
    return (pince.EPAULE_X + rayon * math.cos(q1), rayon * math.sin(q1), hauteur)


CIBLES = [(0.25, 0.0, 0.064), (0.242, -0.006, 0.064), (0.258, 0.008, 0.064),
          (0.25, 0.0, 0.144), (0.23, 0.01, 0.05)]


@pytest.mark.parametrize("cible", CIBLES)
def test_aller_retour_cinematique(cible):
    """L'aller-retour doit être exact : c'est ce qui manquait au premier essai."""
    angles = pince.solution_a_plat(cible)
    position = cinematique_directe(*angles)
    assert math.dist(position, cible) < 1e-6


def test_le_lacet_suit_le_cote_de_la_cible():
    """Une cible à gauche doit donner un lacet positif, sinon le bras part du mauvais côté."""
    gauche = pince.solution_a_plat((0.25, 0.02, 0.064))
    droite = pince.solution_a_plat((0.25, -0.02, 0.064))
    assert gauche[0] > 0.0 > droite[0]


def test_une_cible_hors_de_portee_est_refusee():
    """Mieux vaut une exception qu'une trajectoire qui n'arrive nulle part."""
    with pytest.raises(ValueError):
        pince.solution_a_plat((2.0, 0.0, 0.064))


def test_la_machoire_ne_s_ouvre_pas_au_dela_du_cube():
    """La course fermée doit être inférieure à l'ouverture : sinon les mors ne touchent rien."""
    ouverture = pince.PINCE_FERMEE - pince.PINCE_OUVERTE
    assert 0.0 < ouverture < 0.04
