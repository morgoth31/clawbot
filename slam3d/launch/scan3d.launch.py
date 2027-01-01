"""Scan 3D coloré : RTAB-Map en RGB-D + LiDAR, sans jamais publier de TF.

Différence avec `slam3d.launch.py` : celui-là lance `icp_odometry`, qui publie `odom -> base`
pendant que l'EKF publie la même transformation. Ici l'odométrie est lue dans TF (EKF), et
RTAB-Map calcule son graphe dans son propre repère `carte3d`.

`recaler:=true` (robot) : le pilote Astra rend la profondeur dans `camera_depth_optical_frame`
et la couleur dans `camera_color_optical_frame`. `depth_image_proc` reprojette la première
dans la seconde ; sans cela la couleur est décalée et YOLO lit la profondeur du voisin.
`recaler:=false` (Gazebo) : les deux images partagent déjà `astra_optical_frame`.
"""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import ComposableNodeContainer, Node
from launch_ros.descriptions import ComposableNode

COULEUR, INFO = "/camera/color/image_raw", "/camera/color/camera_info"
RECALEE = "/camera/depth_registered/image_rect"


def _noeuds(context):
    lire = lambda nom: LaunchConfiguration(nom).perform(context)  # noqa: E731
    simule, recaler = lire("use_sim_time") == "true", lire("recaler") == "true"
    noeuds = []
    if recaler:
        noeuds.append(ComposableNodeContainer(
            name="recalage_astra", namespace="", package="rclcpp_components",
            executable="component_container", output="screen",
            composable_node_descriptions=[ComposableNode(
                package="depth_image_proc", plugin="depth_image_proc::RegisterNode",
                name="recalage_profondeur", parameters=[{"use_sim_time": simule}],
                remappings=[("rgb/camera_info", INFO),
                            ("depth/camera_info", "/camera/depth/camera_info"),
                            ("depth/image_rect", "/camera/depth/image_raw"),
                            ("depth_registered/image_rect", RECALEE),
                            ("depth_registered/camera_info",
                             "/camera/depth_registered/camera_info")])]))
    noeuds.append(Node(
        package="rtabmap_slam", executable="rtabmap", name="rtabmap", namespace="scan3d",
        output="screen", arguments=["--delete_db_on_start"] if lire("nouveau") == "true" else [],
        parameters=[{
            "use_sim_time": simule,
            "frame_id": "base_link", "odom_frame_id": "odom", "map_frame_id": "carte3d",
            "publish_tf": False,
            "database_path": lire("db"),
            "subscribe_depth": True, "subscribe_rgb": True, "subscribe_scan": True,
            "approx_sync": True, "approx_sync_max_interval": 0.05,
            "sync_queue_size": 30, "topic_queue_size": 30,
            "qos": 2, "wait_for_transform": 0.3,
            # Le LiDAR recale les poses, l'image sert aux fermetures de boucle et à la couleur.
            "Reg/Strategy": "1", "Reg/Force3DoF": "true",
            "RGBD/NeighborLinkRefining": "true", "RGBD/ProximityBySpace": "true",
            "Icp/CorrespondenceRatio": "0.2", "Icp/VoxelSize": "0.05",
            "RGBD/LinearUpdate": "0.10", "RGBD/AngularUpdate": "0.10",
            "Rtabmap/DetectionRate": "1.0", "Rtabmap/TimeThr": "0",
            "Grid/Sensor": "1", "Grid/3D": "true", "Grid/CellSize": "0.03",
            "Grid/RangeMin": lire("portee_min"), "Grid/RangeMax": "4.0",
            "Mem/NotLinkedNodesKept": "false",
        }],
        remappings=[("rgb/image", COULEUR), ("rgb/camera_info", INFO),
                    ("depth/image", RECALEE if recaler else "/camera/depth/image_raw"),
                    ("scan", "/scan")]))
    return noeuds


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("recaler", default_value="true"),
        DeclareLaunchArgument("nouveau", default_value="false",
                              description="true : efface la base avant de commencer"),
        DeclareLaunchArgument("portee_min", default_value="0.6"),
        DeclareLaunchArgument("db", default_value="/home/jetson/.ros/scan3d.db"),
        OpaqueFunction(function=_noeuds),
    ])
