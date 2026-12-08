"""Lance slam_toolbox avec les parametres valides, sans recharger de graphe.

Depuis P15b, aucun map_file_name, map_start_pose ni map_start_at_dock n'est transmis :
le noeud demarre en mapping sur une grille neuve. Le fichier ne fixe aucun reglage en
propre ; il delegue a clawbot_common.carte_reference, teste par
tests/test_slam_sans_rechargement.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "clawbot_common"))

from clawbot_common.carte_reference import construire_parametres  # noqa: E402
from launch import LaunchDescription  # noqa: E402
from launch_ros.actions import Node  # noqa: E402


def generate_launch_description() -> LaunchDescription:
    parametres = construire_parametres(RACINE)
    return LaunchDescription([
        Node(
            package="slam_toolbox",
            executable="async_slam_toolbox_node",
            name="slam_toolbox",
            output="screen",
            parameters=[parametres],
        ),
    ])
