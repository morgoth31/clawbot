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
"""Objets cherchés par description, puis situés en 3D (P5-03, P5-07).

    image Astra -> yolo_node (YOLOE-26) -> /perception/detections
    détections + profondeur -> localisateur_3d -> /perception/objets_3d

À ajouter à une simulation déjà lancée. Ne pas lancer en même temps `perception_balle` :
les deux publient `/perception/detections`.

`python` : l'interpréteur qui possède torch et ultralytics, s'il diffère de celui de ROS
(sur le robot, le venv de la vision). `detecteur:=false` ne lance que la localisation.
"""
from __future__ import annotations

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration as Valeur
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description() -> LaunchDescription:
    """Détecteur par description et localisateur 3D sur la caméra Astra."""
    temps_simule = ParameterValue(Valeur("use_sim_time"), value_type=bool)
    score = ParameterValue(Valeur("score_min"), value_type=float)
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="true"),
        DeclareLaunchArgument("detecteur", default_value="true"),
        DeclareLaunchArgument("python", default_value=""),
        DeclareLaunchArgument("modele", default_value="",
                              description="yoloe-26s-seg.pt (déjà téléchargé)"),
        DeclareLaunchArgument("encodeur", default_value="",
                              description="mobileclip2_b.ts (déjà téléchargé)"),
        DeclareLaunchArgument("objets", default_value='{"balle_rouge": "red ball"}'),
        DeclareLaunchArgument("repere_fixe", default_value="map"),
        # 0,4 : 66 balles de 4 cm sur 70 et aucune fausse, sur 100 images simulées. Le 0,5
        # par défaut du localisateur vaut pour YOLOv5, dont les scores ne se comparent pas.
        DeclareLaunchArgument("score_min", default_value="0.4"),
        # Le localisateur attend 5 mesures dans cette durée. 1,5 s demande 3,4 détections par
        # seconde : à allonger seulement si le détecteur est plus lent (station sans GPU).
        DeclareLaunchArgument("age_max_s", default_value="1.5"),
        # Le pont Gazebo publie en « fiable ». Pour un pilote réel, vérifier d'abord avec
        # `ros2 topic info -v /camera/depth/image_raw`.
        DeclareLaunchArgument("profondeur_fiable", default_value="true"),
        Node(package="yolo_node", executable="yolo_node", name="yoloe_astra", output="screen",
             prefix=Valeur("python"), condition=IfCondition(Valeur("detecteur")),
             parameters=[{"use_sim_time": temps_simule, "backend": "yoloe",
                          "modele": Valeur("modele"), "encodeur": Valeur("encodeur"),
                          "objets": ParameterValue(Valeur("objets"), value_type=str),
                          "conf_min": score, "image_topic": "/camera/color/image_raw"}]),
        Node(package="clawbot_perception", executable="localisateur_3d", output="screen",
             parameters=[{"use_sim_time": temps_simule, "score_min": score,
                          "age_max_s": ParameterValue(Valeur("age_max_s"), value_type=float),
                          "profondeur_fiable": ParameterValue(Valeur("profondeur_fiable"),
                                                              value_type=bool),
                          "repere_fixe": Valeur("repere_fixe")}],
             remappings=[("detections", "/perception/detections"),
                         ("profondeur", "/camera/depth/image_raw"),
                         ("camera_info", "/camera/depth/camera_info")]),
    ])
