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
"""Détection de la balle rouge : ce qui décide de la position publiée.

Ces fonctions décident où le robot croit voir la balle. Un masque trop large prend le bois
clair pour du rouge ; un barycentre sur *toutes* les taches met la balle à mi-chemin entre
elle-même et un reflet.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

PARENT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "perception_balle", PARENT / "clawbot_sim" / "perception_balle.py")
perception = importlib.util.module_from_spec(_spec)
sys.modules["perception_balle"] = perception
_spec.loader.exec_module(perception)


def _image(couleur: tuple[int, int, int], taille: tuple[int, int] = (20, 20)) -> np.ndarray:
    image = np.zeros((taille[0], taille[1], 3), dtype=np.uint8)
    image[:, :] = couleur
    return image


def _tache(image: np.ndarray, u: int, v: int, rayon: int = 3,
           couleur: tuple[int, int, int] = (220, 30, 30)) -> np.ndarray:
    for y in range(max(0, v - rayon), v + rayon):
        for x in range(max(0, u - rayon), u + rayon):
            image[y, x] = couleur
    return image


def test_le_rouge_est_detecte():
    assert perception.masque_rouge(_image((220, 30, 30)))[0, 0]


def test_le_gris_du_sol_ne_l_est_pas():
    assert not perception.masque_rouge(_image((120, 120, 120)))[0, 0]


def test_une_couleur_pale_est_refusee():
    """Rouge, vert et bleu proches : c'est du sol clair, pas une balle rouge.

    Un seuil sur le seul canal rouge laisserait passer le blanc et le beige ; c'est l'écart
    aux deux autres canaux qui fait la différence.
    """
    assert not perception.masque_rouge(_image((200, 170, 165)))[0, 0]


def test_le_centre_est_le_barycentre_de_la_tache():
    image = _tache(_image((120, 120, 120)), u=5, v=12, rayon=4)
    centre = perception.centre_du_masque(perception.masque_rouge(image))
    assert centre is not None
    u, v, surface = centre
    assert abs(u - 5) <= 1 and abs(v - 12) <= 1
    assert surface == 64


def test_deux_taches_donnent_la_plus_grosse():
    """Le barycentre global tomberait entre les deux, c'est-à-dire sur le sol."""
    image = _tache(_image((120, 120, 120)), u=3, v=3, rayon=1)
    image = _tache(image, u=15, v=15, rayon=4)
    u, v, surface = perception.centre_du_masque(perception.masque_rouge(image))
    assert abs(u - 15) <= 1 and abs(v - 15) <= 1
    assert surface > 36


def test_pas_de_tache_pas_de_detection():
    assert perception.centre_du_masque(perception.masque_rouge(_image((120, 120, 120)))) is None


def test_une_tache_trop_petite_est_ignoree():
    image = _tache(_image((120, 120, 120)), u=10, v=10, rayon=1)
    assert perception.centre_du_masque(perception.masque_rouge(image)) is None


def test_le_seuil_de_pixels_est_respecte():
    # Une bande d'un pixel de haut, assez large pour dépasser le seuil : la largeur de
    # l'image ne doit pas limiter le nombre de pixels allumés.
    masque = np.zeros((1, perception.PIXELS_MIN + 10), dtype=bool)
    masque[0, :perception.PIXELS_MIN - 1] = True
    assert perception.centre_du_masque(masque) is None
    masque[0, perception.PIXELS_MIN - 1] = True
    assert perception.centre_du_masque(masque) is not None
