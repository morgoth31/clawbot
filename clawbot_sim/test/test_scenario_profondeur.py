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
"""Géométrie de la mesure de profondeur : références et pixels.

Ces trois fonctions décident du verdict de l'étape 4. Une erreur de signe sur l'azimut lit
le panneau d'en face (2,9 m au lieu de 1,4 m) ; un oubli de l'offset du capteur consomme
4,4 cm du budget de 5 cm ; une conversion d'encodage à l'aveugle rend 1,5 mm au lieu de 1,5 m.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pytest
from sensor_msgs.msg import CameraInfo, Image

RACINE = Path(__file__).resolve().parent.parent
CHEMIN = RACINE / "scripts" / "scenario_profondeur.py"
_spec = importlib.util.spec_from_file_location("scenario_profondeur", CHEMIN)
scenario = importlib.util.module_from_spec(_spec)
sys.modules["scenario_profondeur"] = scenario
_spec.loader.exec_module(scenario)


def _info() -> CameraInfo:
    info = CameraInfo()
    info.width, info.height = 640, 480
    info.k = [554.4, 0.0, 320.0, 0.0, 554.4, 240.0, 0.0, 0.0, 1.0]
    return info


def test_portee_depuis_l_objectif_depasse_la_distance_au_centre():
    """Le capteur est 4,4 cm derrière le centre : l'oublier, c'est 4,4 cm d'erreur."""
    portee, azimut = scenario.geometrie(2.0, 0.0)
    assert portee == pytest.approx(2.0336, abs=1e-4)
    assert azimut == pytest.approx(0.0, abs=1e-9)


def test_l_azimut_vu_differe_de_l_azimut_pose():
    """Un panneau posé à +15° n'est pas vu exactement à +15° depuis l'objectif."""
    _, vu = scenario.geometrie(1.5, math.radians(15.0))
    assert math.degrees(vu) < 15.0
    assert math.degrees(vu) > 5.0


def test_le_pixel_central_est_le_centre_de_l_image():
    assert scenario.pixel_de_l_azimut(_info(), 0.0) == 320


def test_un_panneau_a_gauche_du_robot_est_a_gauche_dans_l_image():
    """u croît vers la droite de l'image, donc vers les y négatifs du robot."""
    assert scenario.pixel_de_l_azimut(_info(), math.radians(15.0)) < 320
    assert scenario.pixel_de_l_azimut(_info(), math.radians(-15.0)) > 320


def _image(valeurs: list[float], encodage: str = "32FC1") -> Image:
    image = Image()
    image.encoding = encodage
    image.height, image.width = 1, len(valeurs)
    if encodage == "32FC1":
        image.data = np.array(valeurs, dtype=np.float32).tobytes()
    else:
        image.data = np.array([int(v * 1000) for v in valeurs], dtype=np.uint16).tobytes()
    return image


def test_profondeur_en_metres():
    """32FC1 : la valeur est déjà en mètres."""
    assert scenario.profondeur_au_pixel(_image([1.5, 2.0, 3.0]), 1, 0) == 2.0


def test_profondeur_en_millimetres_est_convertie():
    """16UC1 : millimètres. Sans division, 2000 mm passerait pour 2000 m.

    `_image` attend des mètres, comme la donnée réelle : lui passer des millimètres déborde
    l'uint16 et rend une valeur qui n'a plus rien à voir (33,92 m pour 2 m).
    """
    assert scenario.profondeur_au_pixel(_image([1.5, 2.0], "16UC1"), 1, 0) == 2.0


def test_encodage_inconnu_est_refuse():
    """Mieux vaut une exception qu'une distance fausse présentée comme mesurée."""
    with pytest.raises(ValueError):
        scenario.profondeur_au_pixel(_image([1.0], "rgb8"), 0, 0)
