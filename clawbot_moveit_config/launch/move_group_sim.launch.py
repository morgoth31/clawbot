#!/usr/bin/env python3
"""Planification MoveIt sur le modèle commun SIM, exécution désactivée.

Démarrer la pile Gazebo/RViz, puis lancer avec urdf:=<modele.urdf de la session>.
Les tests ROS doivent confirmer l'égalité de robot_description avec le publisher.
"""

import os

import yaml
import xml.etree.ElementTree as ET
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node



def _load(path):
    with open(path, encoding='utf-8') as handle:
        return yaml.safe_load(handle)


def _noeud_sim(context):
    share = get_package_share_directory('clawbot_moveit_config')

    chemin = LaunchConfiguration('urdf').perform(context)
    execution = LaunchConfiguration('execution').perform(context).lower() == 'true'
    with open(chemin, encoding='utf-8') as handle:
        robot_description = handle.read()
    with open(os.path.join(share, 'config', 'clawbot_x3plus.srdf'), encoding='utf-8') as handle:
        semantic = handle.read()

    modele = ET.fromstring(robot_description)
    srdf = ET.fromstring(semantic)
    if modele.get("name") != srdf.get("name"):
        raise ValueError("URDF et SRDF : noms de robot différents")
    controle = modele.find("ros2_control")
    if controle is None or controle.findtext("hardware/plugin") != "gz_ros2_control/GazeboSimSystem":
        raise ValueError("ce lancement exige le modèle généré pour Gazebo")
    kinematics = _load(os.path.join(share, 'config', 'kinematics.yaml'))
    limits = _load(os.path.join(share, 'config', 'joint_limits.yaml'))
    ompl = _load(os.path.join(share, 'config', 'ompl_planning.yaml'))
    controllers = _load(os.path.join(share, 'config', 'moveit_controllers_sim.yaml'))

    parameters = [{
        'robot_description': robot_description,
        'robot_description_semantic': semantic,
        'robot_description_kinematics': kinematics,
        'robot_description_planning': {'joint_limits': limits['joint_limits']},
        # Le groupe arm de la SRDF part de base_link.
        'planning_frame': 'base_link',
        'default_planning_pipeline': 'ompl',
        'planning_pipelines': ['ompl'],
        'ompl': ompl,
        'moveit_controller_manager':
            'moveit_simple_controller_manager/MoveItSimpleControllerManager',
        'moveit_simple_controller_manager': controllers['moveit_simple_controller_manager'],
        'trajectory_execution': {
            'allowed_execution_duration_scaling': 1.2,
            'allowed_goal_duration_margin': 0.5,
            'allowed_start_tolerance': 0.05,
        },
        'use_sim_time': True,
        'allow_trajectory_execution': execution,
        'publish_planning_scene': True,
        'publish_geometry_updates': True,
        'publish_state_updates': True,
        'publish_transforms_updates': True,
    }]

    # Par défaut, planification seule : aucune commande n'est envoyée au bras simulé.
    # Le support caméra est déjà décrit dans le modèle commun ; réévaluer les
    # collisions et l'ancienne scène mast avant d'autoriser l'exécution.
    return [Node(package='moveit_ros_move_group', executable='move_group',
                 name='move_group', output='screen', parameters=parameters)]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('urdf', description='URDF exact généré pour cette session SIM'),
        DeclareLaunchArgument('execution', default_value='false',
                              description='true : les trajectoires partent vers Gazebo'),
        OpaqueFunction(function=_noeud_sim),
    ])
