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
"""SLAM Toolbox et Nav2 par-dessus le lancement unique.

Le point qui compte : **Nav2 ne parle jamais à `/cmd_vel_safe`**. Chaque nœud qui produit
une vitesse publie sur `/cmd_vel/nav`, l'une des quatre sources hiérarchisées du réflexe
(T1.3). Un plan de Nav2 est donc jugé par le même code qu'une consigne de skill ou de
manette, et un obstacle apparu après le calcul du plan arrête la base quand même.

Les nœuds sont listés ici au lieu d'inclure `nav2_bringup`, précisément pour que ce
remappage soit visible et vérifiable : la pile standard sort sur `cmd_vel`, et un
`ros2 topic echo /cmd_vel` muet ne dit pas où la consigne est partie.

SLAM Toolbox fournit `map -> odom` ; Gazebo fournit `odom -> base_link`. Sans les deux,
Nav2 calcule dans le vide et refuse le goal.
"""
from __future__ import annotations

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription, LogInfo,
                            TimerAction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

RACINE_DEPOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

#: Topic de sortie de Nav2 : une des quatre sources du réflexe, jamais la sortie de S1.
TOPIC_NAV = "/cmd_vel/nav"


def _config(nom: str) -> str:
    """Chemin d'un fichier de configuration, dans l'installation ou dans le dépôt."""
    installe = os.path.join(get_package_share_directory("clawbot_sim"), "config", nom)
    if os.path.exists(installe):
        return installe
    return os.path.join(RACINE_DEPOT, "clawbot_sim", "config", nom)


def generate_launch_description() -> LaunchDescription:
    """Démarre la simulation dans la pièce, SLAM puis Nav2."""
    monde = LaunchConfiguration("monde")
    sans_ecran = LaunchConfiguration("headless")
    jeton = LaunchConfiguration("jeton_operateur")
    parametres = _config("nav2.yaml")

    sim = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(os.path.dirname(__file__), "sim.launch.py")),
        launch_arguments={
            "monde": monde,
            "headless": sans_ecran,
            "jeton_operateur": jeton,
            "backend": "sim",
            "autorite": LaunchConfiguration("autorite"),
            # Sans cet argument le monde charge le bras a zero, et le passage zero ->
            # transport depasse la tolerance du controleur : le bras n'arrive jamais en
            # transport, et preparer_transport_sim refuse d'armer la base.
            "pose_initiale": LaunchConfiguration("pose_initiale"),
        }.items(),
    )

    slam = Node(
        package="slam_toolbox",
        executable="async_slam_toolbox_node",
        name="slam_toolbox",
        output="screen",
        parameters=[_config("slam.yaml"), {"use_sim_time": True}],
    )

    # Un nœud = une remise à zéro de la carte : sans cela, une carte à moitié construite
    # survivrait à un redémarrage et fausserait la mesure suivante.
    vers_nav = [("cmd_vel", TOPIC_NAV)]

    controleur = Node(package="nav2_controller", executable="controller_server",
                      name="controller_server", output="screen",
                      parameters=[parametres, {"use_sim_time": True}],
                      remappings=vers_nav)
    planificateur = Node(package="nav2_planner", executable="planner_server",
                         name="planner_server", output="screen",
                         parameters=[parametres, {"use_sim_time": True}])
    comportements = Node(package="nav2_behaviors", executable="behavior_server",
                         name="behavior_server", output="screen",
                         parameters=[parametres, {"use_sim_time": True}],
                         remappings=vers_nav)
    arbre = Node(package="nav2_bt_navigator", executable="bt_navigator",
                 name="bt_navigator", output="screen",
                 parameters=[parametres, {"use_sim_time": True}])
    gestionnaire = Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
                        name="lifecycle_manager_navigation", output="screen",
                        parameters=[{"use_sim_time": True, "autostart": True,
                                     "node_names": ["controller_server",
                                                    "planner_server",
                                                    "behavior_server",
                                                    "bt_navigator"]}])

    return LaunchDescription([
        DeclareLaunchArgument("monde", default_value="piece.sdf",
                              description="fichier de monde dans clawbot_sim/worlds"),
        DeclareLaunchArgument("headless", default_value="true"),
        DeclareLaunchArgument("jeton_operateur", default_value="/tmp/clawbot_sim_jeton"),
        DeclareLaunchArgument("pose_initiale", default_value="transport",
                              description="pose articulaire au chargement : zero | transport"),
        DeclareLaunchArgument("autorite", default_value="arbitre",
                              description="autorité sûreté : arbitre (défaut) ou etat (P2-01)"),
        LogInfo(msg=["clawbot nav : pièce fermée, SLAM Toolbox, Nav2 -> ", TOPIC_NAV]),
        sim,
        slam,
        # Nav2 démarre vingt secondes après SLAM, et pas avant : sa carte globale est bâtie
        # sur le topic `/map` (couche statique), qui n'existe qu'une fois la première mesure
        # traitée. Configuré trop tôt, le serveur reste « inactive » pour toujours — le goal
        # est alors refusé, et le refus ne dit pas pourquoi.
        TimerAction(period=20.0, actions=[controleur, planificateur, comportements,
                                          arbre, gestionnaire]),
    ])
