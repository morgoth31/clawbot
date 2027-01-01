"""Serveurs Nav2 sans localisation, sortie sur /cmd_vel/nav.

Chaîne de vitesse : contrôleur et comportements -> /cmd_vel/nav_brut -> velocity_smoother ->
/cmd_vel/nav -> S1. Les comportements (reculer, tourner) passent aussi par le lisseur ; dans
`nav2_bringup` pour Humble ils publient directement sur /cmd_vel.

Utilisé par `navigation.launch.py` (carte connue, AMCL) et `exploration.launch.py` (SLAM).
"""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

BRUT, SORTIE = "/cmd_vel/nav_brut", "/cmd_vel/nav"
SERVEURS = (
    ("nav2_controller", "controller_server", [("cmd_vel", BRUT)]),
    ("nav2_smoother", "smoother_server", []),
    ("nav2_planner", "planner_server", []),
    ("nav2_behaviors", "behavior_server", [("cmd_vel", BRUT)]),
    ("nav2_bt_navigator", "bt_navigator", []),
    ("nav2_waypoint_follower", "waypoint_follower", []),
    ("nav2_velocity_smoother", "velocity_smoother",
     [("cmd_vel", BRUT), ("cmd_vel_smoothed", SORTIE)]),
)


def _noeuds(context):
    simule = LaunchConfiguration("use_sim_time").perform(context).lower() == "true"
    parametres = [LaunchConfiguration("params_file").perform(context)]
    surcharge = LaunchConfiguration("surcharge").perform(context)
    parametres += [f for f in surcharge.split(",") if f]
    parametres.append({"use_sim_time": simule})
    noeuds = [Node(package=paquet, executable=nom, name=nom, output="screen",
                   parameters=parametres, remappings=liens)
              for paquet, nom, liens in SERVEURS]
    noeuds.append(Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
                       name="lifecycle_manager_navigation", output="screen",
                       parameters=[{"use_sim_time": simule, "autostart": True,
                                    "node_names": [nom for _, nom, _ in SERVEURS]}]))
    return noeuds


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("params_file"),
        DeclareLaunchArgument("surcharge", default_value="",
                              description="fichiers YAML prioritaires, séparés par des virgules"),
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        OpaqueFunction(function=_noeuds),
    ])
