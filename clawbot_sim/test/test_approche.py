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
"""Tests de la géométrie d'approche : la base s'arrête là où le bras atteint.

Ces tests ne mesurent pas le robot : ils mesurent le calcul, et ils doivent tomber en
quelques secondes. Sans eux, une erreur de repère (épaule en retrait, hauteur de la balle)
se manifeste six minutes plus tard par « la pince n'attrape pas », ce qui envoie chercher
la faute dans le contrôleur du bras.
"""
from __future__ import annotations

import math

import pytest

from clawbot_sim.approche import (EPAULE_X, PORTEE_MAX_M, PORTEE_MIN_M, distance_dans_fenetre,
                                  fenetre_compatible, fenetre_saisie,
                                  objet_dans_le_plan_de_scan, point_d_arret, pose_approche)

#: Balle posée au sol : rayon 4 cm, centre à 4 cm.
HAUTEUR_BALLE_M = 0.04


def test_fenetre_a_hauteur_de_balle_est_bornee_par_les_deux_portees() -> None:
    """À 4 cm du sol, la couronne atteignable est étroite : c'est elle qui fixe l'arrêt."""
    rayon_min, rayon_max = fenetre_saisie(HAUTEUR_BALLE_M)
    denivele = 0.225 - HAUTEUR_BALLE_M
    assert rayon_max == pytest.approx(math.sqrt(PORTEE_MAX_M ** 2 - denivele ** 2))
    assert rayon_min == pytest.approx(math.sqrt(PORTEE_MIN_M ** 2 - denivele ** 2))
    assert 0.29 < rayon_max < 0.31
    assert 0.15 < rayon_min < 0.17


def test_une_balle_trop_haute_est_refusee() -> None:
    """Le bras ne monte pas indéfiniment : le calcul doit le dire, pas rendre NaN."""
    with pytest.raises(ValueError):
        fenetre_saisie(0.225 + PORTEE_MAX_M + 0.01)


def test_pose_approche_place_la_balle_dans_la_fenetre_devant_le_robot() -> None:
    """La distance attendue tombe dans la couronne, et le cap regarde la balle."""
    balle = (1.5, 0.5)
    x, y, lacet, distance = pose_approche(balle, (0.0, 0.0), HAUTEUR_BALLE_M)
    assert distance == pytest.approx(0.3045 - 0.02 - 0.05, abs=1e-3)
    assert math.hypot(balle[0] - x, balle[1] - y) == pytest.approx(distance, abs=1e-6)
    assert lacet == pytest.approx(math.atan2(0.5, 1.5), abs=1e-9)
    # La balle est devant l'épaule, pas derrière ni sous le châssis : la distance se mesure
    # depuis l'axe d'épaule, en retrait de |EPAULE_X| par rapport au centre de la base.
    assert distance - EPAULE_X > 0.24


def test_la_pose_est_independante_de_la_distance_initiale() -> None:
    """Partir de 1,5 m ou de 3 m doit donner exactement le même point d'arrêt."""
    balle = (2.0, 0.0)
    proche = pose_approche(balle, (1.0, 0.0), HAUTEUR_BALLE_M)
    loin = pose_approche(balle, (0.0, 0.0), HAUTEUR_BALLE_M)
    assert proche[:3] == pytest.approx(loin[:3])


def test_un_objet_a_un_metre_n_est_pas_a_portee() -> None:
    """Le critère d'un mètre est réfuté par le calcul, pas par une opinion."""
    assert not distance_dans_fenetre(1.0, HAUTEUR_BALLE_M)
    assert not distance_dans_fenetre(0.50, HAUTEUR_BALLE_M)


def test_la_distance_d_arret_calculee_est_a_portee() -> None:
    """Réciprocité : la position que le calcul propose passe son propre contrôle."""
    _, _, _, distance = pose_approche((1.5, 0.5), (0.0, 0.0), HAUTEUR_BALLE_M)
    assert distance_dans_fenetre(distance, HAUTEUR_BALLE_M)


def test_une_balle_au_sol_est_hors_de_portee_avec_les_obstacles_actifs() -> None:
    """Mesuré : saisir une balle de 4 cm au sol est incompatible avec Nav2, et il faut le dire.

    Le bras atteint au mieux 0,255 m du centre de la base à 4 cm de hauteur ; Nav2 interdit au
    centre du robot d'approcher un obstacle à moins de 0,22 + 0,04 = 0,26 m. Les deux fenêtres
    ne se rencontrent pas : aucune position d'arrêt ne satisfait les deux.
    """
    assert fenetre_compatible(HAUTEUR_BALLE_M, 0.04) is None
    assert point_d_arret(HAUTEUR_BALLE_M, 0.04) is None


def test_un_objet_au_dessus_du_plan_de_scan_est_a_portee() -> None:
    """À 20 cm de haut, l'objet échappe au LiDAR : la fenêtre s'ouvre et c'est le bras qui décide.

    Mesuré dans Gazebo : au sol, le réflexe arrête la base à 0,51 m (`status: obstacle`) ;
    au-dessus du plan de balayage, il ne la voit plus et Nav2 peut approcher.
    """
    assert not objet_dans_le_plan_de_scan(0.20, 0.04)
    assert objet_dans_le_plan_de_scan(0.04, 0.04)
    fenetre = fenetre_compatible(0.20, 0.04)
    assert fenetre is not None
    assert fenetre[0] == pytest.approx(0.22, abs=1e-6)   # seule la garde du robot
    assert 0.30 < fenetre[1] < 0.31
    arret = point_d_arret(0.20, 0.04)
    assert arret is not None and fenetre[0] <= arret <= fenetre[1]
    # La position d'arrêt doit laisser la balle dans la couronne du bras.
    assert distance_dans_fenetre(arret, 0.20)


def test_une_balle_confondue_avec_la_base_leve() -> None:
    """Pas de direction, pas de pose : mieux vaut une exception qu'un cap arbitraire."""
    with pytest.raises(ValueError):
        pose_approche((0.0, 0.0), (0.0, 0.0), HAUTEUR_BALLE_M)
