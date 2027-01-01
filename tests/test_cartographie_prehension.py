"""Garde-fous statiques des défauts trouvés en exécutant la chaîne (2027-01-01)."""
import re
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[1]
XACRO = (RACINE / "urdf" / "clawbot.urdf.xacro").read_text(encoding="utf-8")


def _pont():
    flux = yaml.safe_load((RACINE / "clawbot_sim/config/pont.yaml").read_text(encoding="utf-8"))
    return {f["ros_topic_name"]: f["gz_topic_name"] for f in flux}


def test_nav2_sort_sur_un_topic_lu_par_s1():
    noyau = (RACINE / "launch/nav2_noyau.launch.py").read_text(encoding="utf-8")
    s1 = (RACINE / "s1_reflexes/src/reflex_translation_node.cpp").read_text(encoding="utf-8")
    assert 'SORTIE = "/cmd_vel/nav_brut", "/cmd_vel/nav"' in noyau
    assert '"/cmd_vel/nav"' in s1
    assert "bringup_launch.py\")" not in (RACINE / "launch/navigation.launch.py").read_text(
        encoding="utf-8")


def test_slam_identique_en_simulation_et_sur_robot():
    lire = lambda p: yaml.safe_load((RACINE / p).read_text(encoding="utf-8"))[  # noqa: E731
        "slam_toolbox"]["ros__parameters"]
    sim, robot = lire("clawbot_sim/config/slam.yaml"), lire("config/slam_toolbox_mapping.yaml")
    for cle in ("minimum_travel_distance", "minimum_travel_heading", "min_laser_range",
                "max_laser_range", "minimum_time_interval", "map_update_interval",
                "correlation_search_space_dimension", "resolution", "base_frame"):
        assert sim[cle] == robot[cle], cle
    unite = (RACINE / "services/clawbot-slam.service").read_text(encoding="utf-8")
    assert "slam_toolbox_mapping.yaml" in unite


def test_le_chassis_simule_ne_descend_pas_sous_les_roues():
    taille, centre = re.search(
        r'<xacro:boite taille="0\.2999 [\d.]+ ([\d.]+)" centre="-0\.0047 0 (-[\d.]+)"', XACRO
    ).groups()
    bas_chassis = float(centre) - float(taille) / 2
    bas_roues = -0.03600 - 0.03974
    assert bas_chassis > bas_roues + 0.005


def test_chaque_camera_a_ses_propres_intrinseques():
    pont = _pont()
    assert "/camera_info" not in pont.values()
    # Contournement gz-sensors < 6.9 : la profondeur lit les intrinsèques de la couleur.
    assert pont["/camera/depth/camera_info"] == "/astra_rgb/camera_info"
    assert pont["/wrist_camera/camera_info"] == "/wrist_camera/camera_info"


def test_les_biellettes_de_la_pince_ne_bloquent_pas_moveit():
    srdf = (RACINE / "clawbot_moveit_config/config/clawbot_x3plus.srdf").read_text(
        encoding="utf-8")
    paires = {frozenset(p) for p in re.findall(
        r'disable_collisions link1="(\w+)" link2="(\w+)"', srdf)}
    for a, b in (("llink2", "llink3"), ("rlink2", "rlink3"), ("llink1", "rlink1")):
        assert frozenset((a, b)) in paires


def test_le_scan_3d_ne_publie_pas_de_tf():
    source = (RACINE / "slam3d/launch/scan3d.launch.py").read_text(encoding="utf-8")
    assert '"publish_tf": False' in source and 'executable="icp_odometry"' not in source


def test_demarrer_l_exploration_ne_fait_pas_partir_le_robot():
    source = (RACINE / "launch/exploration.launch.py").read_text(encoding="utf-8")
    assert 'DeclareLaunchArgument("explorer", default_value="false")' in source
    assert "explorer:=true" not in (RACINE / "services/clawbot-exploration.service").read_text()
