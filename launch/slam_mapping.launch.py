"""Lance slam_toolbox en rechargeant la carte serialisee de reference si elle existe.

Le fichier ne fixe aucun reglage en propre : il delegue a
clawbot_common.carte_reference, teste par tests/test_slam_mapping_params.py. Une
premiere mise en service, sans .posegraph, demarre donc sur une grille vide.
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
