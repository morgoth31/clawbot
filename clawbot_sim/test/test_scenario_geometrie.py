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
"""Géométrie de mesure du scénario SIL, sans ROS ni Gazebo.

Ces deux fonctions décident de ce qu'on peut affirmer après un essai : sans elles, le
scénario ne sait mesurer qu'un déplacement avant, et une rotation parfaitement exécutée
serait rapportée comme un écart de 100 %.
"""
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

from scenario_deplacement import composantes, lacet  # noqa: E402


def test_composantes_avance():
    """Une demande avant ne touche ni au latéral ni à la rotation."""
    assert composantes(dx=0.30) == (0.30, 0.0, 0.0)


def test_composantes_lateral():
    """Une demande latérale seule reste latérale."""
    assert composantes(dy=-0.20) == (0.0, -0.20, 0.0)


def test_composantes_rotation():
    """Une demande de rotation seule donne un lacet, sans translation."""
    assert composantes(dyaw=1.5708)[2] == 1.5708
    assert composantes(dyaw=1.5708)[0] == 0.0


def test_composantes_les_zero_restent_des_zero():
    """Aucune valeur inventée quand tout est nul (cas de l'arrêt)."""
    assert composantes() == (0.0, 0.0, 0.0)


def test_lacet_quart_de_tour():
    """Quaternion de +90° autour de z → lacet de π/2."""
    q = (0.0, 0.0, math.sin(math.pi / 4), math.cos(math.pi / 4))
    assert abs(lacet(q) - math.pi / 2) < 1e-6


def test_lacet_demi_tour():
    """Quaternion de 180° → |lacet| = π (le signe dépend du chemin, l'amplitude non)."""
    assert abs(abs(lacet((0.0, 0.0, 1.0, 0.0))) - math.pi) < 1e-6


def test_lacet_identite():
    """Quaternion neutre → lacet nul."""
    assert abs(lacet((0.0, 0.0, 0.0, 1.0))) < 1e-9
