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
"""Cinématique du backend factice : trois axes, et rien d'inventé sur une entrée douteuse."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

PARENT = Path(__file__).resolve().parent.parent
if str(PARENT) not in sys.path:
    sys.path.insert(0, str(PARENT))

from clawbot_sim.materiel_factice import integrer_pose  # noqa: E402


def test_avance_tout_droit():
    """0,20 m/s pendant 1 s : 0,20 m devant, rien sur les côtés, pas de lacet."""
    x, y, lacet = integrer_pose(0.0, 0.0, 0.0, 0.20, 0.0, 0.0, 1.0)
    assert x == pytest.approx(0.20)
    assert y == pytest.approx(0.0)
    assert lacet == pytest.approx(0.0)


def test_lateral_gauche_ne_change_que_y():
    """Le lateral est ce qui distingue une base mecanum d'un chariot : y doit bouger."""
    x, y, lacet = integrer_pose(0.0, 0.0, 0.0, 0.0, 0.20, 0.0, 1.0)
    assert x == pytest.approx(0.0, abs=1e-12)
    assert y == pytest.approx(0.20)
    assert lacet == pytest.approx(0.0)


def test_rotation_pure_ne_deplace_pas_le_centre():
    x, y, lacet = integrer_pose(0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0)
    assert (x, y) == (0.0, 0.0)
    assert lacet == pytest.approx(1.0)


def test_lateral_suit_le_cap():
    """Cap à +90° : une avance devient un déplacement en y négatif dans le repère monde."""
    x, y, _ = integrer_pose(0.0, 0.0, math.pi / 2.0, 0.20, 0.0, 0.0, 1.0)
    assert x == pytest.approx(0.0, abs=1e-12)
    assert y == pytest.approx(0.20)


def test_integration_en_deux_pas_egale_un_pas():
    """Découper le temps ne doit pas changer la trajectoire d'un mouvement constant."""
    un = integrer_pose(0.0, 0.0, 0.0, 0.15, 0.0, 0.0, 0.4)
    deux = integrer_pose(*integrer_pose(0.0, 0.0, 0.0, 0.15, 0.0, 0.0, 0.2)[:3],
                         0.15, 0.0, 0.0, 0.2)
    assert deux[0] == pytest.approx(un[0])


@pytest.mark.parametrize("dt", [0.0, -0.1, float("nan"), float("inf")])
def test_pas_de_temps_impossible_ne_bouge_rien(dt):
    """Un dt nul, négatif ou non fini laisse la pose intacte au lieu de la corrompre."""
    assert integrer_pose(1.0, 2.0, 0.5, 0.2, 0.2, 0.2, dt) == (1.0, 2.0, 0.5)


def test_consigne_non_finie_ne_bouge_rien():
    assert integrer_pose(1.0, 2.0, 0.5, float("nan"), 0.0, 0.0, 0.1) == (1.0, 2.0, 0.5)
