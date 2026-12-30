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
"""Où la base doit-elle s'arrêter pour que le bras atteigne l'objet ?

Le critère « s'arrêter à un mètre de la balle » ne dit rien sur la préhension : le bras
simulé atteint 0,356 m depuis l'épaule, et l'épaule est à 5 cm derrière le centre de la
base. Un objet à un mètre est donc **hors de portée**, même si la navigation a réussi.

Ce module rend la seule grandeur qui compte : la position de la base telle que le point de
saisie tombe dans la fenêtre atteignable du bras, à la hauteur réelle de l'objet, avec le
robot tourné vers lui. Il ne dépend ni de ROS ni de Gazebo : les tests tournent en cinq
secondes, et une erreur de géométrie ne se déguise pas en échec de la pince.

Repère : `base_link`, x vers l'avant, y vers la gauche, z vers le haut.
"""
from __future__ import annotations

import math

#: Abscisse de l'axe d'épaule dans `base_link` (négative : l'épaule est en retrait).
EPAULE_X = -0.05
#: Hauteur de l'axe d'épaule dans `base_link`.
EPAULE_Z = 0.225
#: Longueur du bras (épaule -> poignet).
PORTEE_1_M = 0.30
#: Distance poignet -> plan des mors : 5,5 cm devant, 1,2 cm de côté.
PORTEE_2_M = math.hypot(0.055, 0.012)
#: Portée maximale depuis l'axe d'épaule, mors compris.
PORTEE_MAX_M = PORTEE_1_M + PORTEE_2_M
#: Portée minimale : les deux segments repliés l'un sur l'autre.
PORTEE_MIN_M = abs(PORTEE_1_M - PORTEE_2_M)


def fenetre_saisie(hauteur_cible_m: float, epaule_z_m: float = EPAULE_Z) -> tuple[float, float]:
    """Distances horizontales (depuis l'épaule) où le bras atteint cette hauteur.

    Un bras à deux segments atteint une **couronne** dans le plan vertical : à une hauteur
    donnée, la distance horizontale est bornée par la portée maximale (bras tendu) et par la
    portée minimale (bras replié). Les deux bornes comptent : viser trop près échoue aussi.
    """
    denivele = epaule_z_m - hauteur_cible_m
    if denivele >= PORTEE_MAX_M:
        raise ValueError(
            f"hauteur {hauteur_cible_m:.3f} m hors de portée : le bras descend au mieux à "
            f"{epaule_z_m - PORTEE_MAX_M:.3f} m")
    if denivele <= -PORTEE_MAX_M:
        raise ValueError(f"hauteur {hauteur_cible_m:.3f} m trop haute pour le bras")
    rayon_max = math.sqrt(PORTEE_MAX_M ** 2 - denivele ** 2)
    rayon_min = math.sqrt(max(0.0, PORTEE_MIN_M ** 2 - denivele ** 2))
    if rayon_min > rayon_max:
        raise ValueError(f"hauteur {hauteur_cible_m:.3f} m : fenêtre vide")
    return rayon_min, rayon_max


#: Rayon d'encombrement de la base utilisé par le planificateur local (`robot_radius`).
RAYON_ROBOT_M = 0.22
#: Hauteur du plan de balayage du LiDAR dans `base_link` : 0,0319 m (origine du joint
#: `laser_joint` dans `urdf/clawbot_x3plus.urdf`) + 0,0322 m (pose du capteur dans
#: `models/clawbot/model.sdf`). Un objet qui coupe ce plan est vu par les réflexes **et**
#: marqué dans la couche d'obstacles ; un objet au-dessus ne l'est pas.
HAUTEUR_PLAN_SCAN_M = 0.0641


def objet_dans_le_plan_de_scan(hauteur_cible_m: float, rayon_objet_m: float,
                               hauteur_plan_m: float = HAUTEUR_PLAN_SCAN_M) -> bool:
    """L'objet coupe-t-il le plan de balayage du LiDAR ?

    Cette question décide de tout l'approchement : un objet vu par le LiDAR déclenche
    l'arrêt du réflexe (mesuré : `status: obstacle`, `demande_vx 0,0842 → vx 0,0000` à
    0,51 m de la balle) et interdit à Nav2 d'entrer dans son rayon inscrit. Le même objet
    posé plus haut échappe au plan de balayage, et la base peut alors s'approcher à la
    distance que le bras exige.
    """
    return (hauteur_cible_m - rayon_objet_m <= hauteur_plan_m
            <= hauteur_cible_m + rayon_objet_m)


def distance_navigation_min(rayon_objet_m: float, rayon_robot_m: float = RAYON_ROBOT_M,
                            marge_m: float = 0.02,
                            objet_dans_plan: bool = True) -> float:
    """Distance la plus courte que Nav2 autorise entre la base et un objet-obstacle.

    Un objet que l'on veut saisir reste un obstacle : le planificateur interdit au centre du
    robot d'entrer dans le rayon inscrit (rayon robot + rayon objet). S'arrêter plus près
    suppose donc de désactiver la détection d'obstacles — ce qui n'est pas une solution.
    """
    # Un objet hors du plan de balayage n'est ni vu par le LiDAR ni marqué dans la carte :
    # seule la garde du rayon robot s'applique, et c'est le bras qui décide.
    rayon_obstacle = rayon_objet_m if objet_dans_plan else 0.0
    return rayon_robot_m + rayon_obstacle + marge_m


def fenetre_compatible(hauteur_cible_m: float, rayon_objet_m: float,
                       rayon_robot_m: float = RAYON_ROBOT_M,
                       marge_bras_m: float = 0.0, marge_nav_m: float = 0.0
                       ) -> tuple[float, float] | None:
    """Intervalle de distances base-objet où **navigation et bras** sont satisfaits.

    Rend `None` quand les deux contraintes ne se rencontrent pas — et c'est un résultat, pas
    une erreur : sur ce robot, saisir une balle de 4 cm posée au sol demande une distance
    inférieure à ce que Nav2 autorise. Il faut alors changer la situation (surélever l'objet)
    ou allonger le bras, pas rogner un seuil.
    """
    rayon_min, rayon_max = fenetre_saisie(hauteur_cible_m)
    bras_max = rayon_max - marge_bras_m + EPAULE_X
    bras_min = rayon_min + EPAULE_X
    nav_min = distance_navigation_min(rayon_objet_m, rayon_robot_m, marge_nav_m,
                                      objet_dans_plan=objet_dans_le_plan_de_scan(
                                          hauteur_cible_m, rayon_objet_m))
    if nav_min > bras_max:
        return None
    return max(nav_min, bras_min), bras_max


def point_d_arret(hauteur_cible_m: float, rayon_objet_m: float,
                  rayon_robot_m: float = RAYON_ROBOT_M) -> float | None:
    """Distance d'arrêt qui laisse de la marge des deux côtés, ou `None` si c'est impossible.

    Viser une borne (portée maximale, ou rayon d'exclusion de Nav2) place l'arrêt sur une
    limite : quelques centimètres d'erreur de la base suffisent à sortir de la fenêtre. Le
    milieu de l'intervalle répartit l'erreur sur les deux contraintes.
    """
    fenetre = fenetre_compatible(hauteur_cible_m, rayon_objet_m, rayon_robot_m)
    if fenetre is None:
        return None
    return 0.5 * (fenetre[0] + fenetre[1])


def pose_approche(balle: tuple[float, float], depuis: tuple[float, float],
                  hauteur_cible_m: float = 0.04,
                  marge_m: float = 0.02,
                  distance_min_m: float = 0.0) -> tuple[float, float, float, float]:
    """Pose de base (x, y, lacet) et distance balle attendue, pour saisir la balle.

    Le robot s'arrête sur la droite qui le joint à la balle, à la distance où l'épaule est à
    `rayon_max - marge` de celle-ci : le point de saisie reste dans la couronne atteignable,
    et l'objet reste du bon côté (devant, pas sous le châssis).

    `marge_m` n'est pas un confort : viser exactement la portée maximale demande au bras de
    tendre complètement, ce qu'aucun contrôleur ne tient à quelques millimètres près — la
    marge réserve l'erreur d'arrêt de la base.
    """
    rayon_min, rayon_max = fenetre_saisie(hauteur_cible_m)
    rayon = rayon_max - marge_m
    if rayon < rayon_min:
        raise ValueError(
            f"marge {marge_m:.3f} m trop grande : rayon {rayon:.3f} m sous le minimum "
            f"atteignable {rayon_min:.3f} m")
    # L'épaule est en retrait de |EPAULE_X| : la base doit être plus près que le rayon.
    distance_base = max(rayon + EPAULE_X, distance_min_m)
    if distance_base <= 0.0:
        raise ValueError(
            f"balle à hauteur {hauteur_cible_m:.3f} m : le bras ne peut pas l'atteindre "
            f"depuis l'avant de la base (distance calculée {distance_base:.3f} m)")
    dx, dy = balle[0] - depuis[0], balle[1] - depuis[1]
    norme = math.hypot(dx, dy)
    if norme < 1e-6:
        raise ValueError("balle confondue avec la base : direction indéfinie")
    ux, uy = dx / norme, dy / norme
    x = balle[0] - distance_base * ux
    y = balle[1] - distance_base * uy
    # Le cap suit la direction d'approche : la caméra et le bras regardent la balle.
    lacet = math.atan2(uy, ux)
    return x, y, lacet, distance_base


def distance_dans_fenetre(distance_m: float, hauteur_cible_m: float = 0.04) -> bool:
    """La balle est-elle réellement à portée, une fois la base arrêtée ?

    La distance se mesure depuis l'axe d'épaule, pas depuis le centre de la base : c'est la
    conversion que le critère « à moins d'un mètre » oublie.
    """
    rayon_min, rayon_max = fenetre_saisie(hauteur_cible_m)
    rayon = distance_m - EPAULE_X
    return rayon_min <= rayon <= rayon_max
