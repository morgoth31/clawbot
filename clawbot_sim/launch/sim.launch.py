"""Lancement de la simulation : Gazebo Fortress, description du robot, pont ROS.

Un seul fichier pour les trois modes (spécification §8) ; ici, mode `sim` seulement :

  gz sim (monde)            les capteurs et les moteurs sont simulés
  robot_state_publisher     publie la description et /joint_states depuis l'URDF
  spawn du modèle           le robot apparaît dans le monde (best effort)
  RViz (option)             affichage, sur la station

Ce qui n'est pas encore là et qui vient à l'étape 2 : `gz_ros2_control` (la base ne
roule pas encore sous Gazebo) et les plugins LiDAR/IMU/Astra. Le lancement le dit au
lieu de laisser croire que le robot est pilotable.
"""
from __future__ import annotations

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, LogInfo, TimerAction
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    partage_sim = get_package_share_directory("clawbot_sim")
    monde = os.path.join(partage_sim, "worlds", "vide.sdf")
    urdf = os.path.join(os.path.dirname(partage_sim), "..", "..", "..", "urdf",
                        "clawbot_x3plus.urdf")
    # Repli : la description publiée par le paquet, sinon le fichier à la racine du dépôt.
    if not os.path.exists(urdf):
        urdf = "/ws/urdf/clawbot_x3plus.urdf"
    with open(urdf, "r", encoding="utf-8") as flux:
        description = flux.read()

    rviz = LaunchConfiguration("rviz")
    headless = LaunchConfiguration("headless")

    return LaunchDescription([
        DeclareLaunchArgument("rviz", default_value="false",
                              description="ouvrir RViz2 (station avec écran)"),
        DeclareLaunchArgument("headless", default_value="false",
                              description="Gazebo sans interface graphique"),

        LogInfo(msg="clawbot sim : Gazebo Fortress + description + pont ROS "
                    "(base non pilotée tant que gz_ros2_control n'est pas branché — étape 2)"),

        # Sans écran, Gazebo ne doit pas tenter d'ouvrir sa fenêtre Qt : elle plante et
        # laisse une trace d'erreur alors que le serveur, lui, tourne. `-s` = serveur seul.
        ExecuteProcess(
            cmd=["ign", "gazebo", "-r", "-v", "2", monde],
            additional_env={"IGN_GAZEBO_RESOURCE_PATH": os.path.dirname(monde)},
            output="screen",
            condition=UnlessCondition(headless),
        ),
        ExecuteProcess(
            cmd=["ign", "gazebo", "-s", "-r", "-v", "2", monde],
            additional_env={"IGN_GAZEBO_RESOURCE_PATH": os.path.dirname(monde)},
            output="screen",
            condition=IfCondition(headless),
        ),

        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            output="screen",
            parameters=[{"robot_description": description, "use_sim_time": True}],
        ),

        # Le robot est posé dans le monde dès que Gazebo écoute.
        TimerAction(period=6.0, actions=[
            ExecuteProcess(
                cmd=["ros2", "run", "ros_gz_sim", "create", "-topic", "robot_description",
                     "-name", "clawbot", "-x", "0", "-y", "0", "-z", "0.1"],
                output="screen",
            ),
        ]),

        TimerAction(period=3.0, actions=[
            Node(
                package="rviz2",
                executable="rviz2",
                name="rviz2",
                output="screen",
                arguments=["-d", LaunchConfiguration("rviz_config", default=os.path.join(
                    os.path.dirname(partage_sim), "..", "..", "..", "rviz", "clawbot.rviz"))],
                parameters=[{"use_sim_time": True}],
                condition=IfCondition(rviz),
            ),
        ]),
    ])
