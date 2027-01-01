"""Cartographie autonome : SLAM Toolbox + Nav2 (sans AMCL) + explore_lite.

SLAM publie seul `map -> odom`. C'est AMCL, pas Nav2, qui est incompatible avec SLAM : les
unités clawbot-slam et clawbot-nav2 restent donc exclusives, et cette troisième les remplace.

`explorer:=false` par défaut : lancer la pile ne fait jamais partir le robot. L'explorateur
démarre par un acte séparé (`explorer:=true`, ou le skill `explore`).
"""
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node

RACINE = Path(__file__).resolve().parents[1]


def generate_launch_description():
    simule = LaunchConfiguration("use_sim_time")
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("explorer", default_value="false"),
        DeclareLaunchArgument("controleur", default_value="rpp", choices=["rpp", "mppi"]),
        Node(package="slam_toolbox", executable="async_slam_toolbox_node", name="slam_toolbox",
             output="screen",
             parameters=[str(RACINE / "config" / "slam_toolbox_mapping.yaml"),
                         {"use_sim_time": simule}]),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(RACINE / "launch" / "nav2_noyau.launch.py")),
            launch_arguments={"params_file": str(RACINE / "config" / "nav2_clawbot.yaml"),
                              "surcharge": [
                                  str(RACINE / "config" / "nav2_exploration.yaml"),
                                  PythonExpression([
                                      "'," + str(RACINE / "config" / "nav2_mppi.yaml")
                                      + "' if '", LaunchConfiguration("controleur"),
                                      "' == 'mppi' else ''"])],
                              "use_sim_time": simule}.items()),
        Node(package="explore_lite", executable="explore", name="explore_node", output="screen",
             condition=IfCondition(LaunchConfiguration("explorer")),
             parameters=[str(RACINE / "config" / "explore.yaml"), {"use_sim_time": simule}]),
    ])
