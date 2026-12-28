"""Tests TDD anti-contournement pour CB-033 (classificateur A/B/C/D) et cohérence URDF CB-032."""
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.evolution_classifier import EvolutionCategory, classify_change  # noqa: E402


def test_classifier_categories_a_b_c_d():
    assert classify_change(["docs/notes.md", "knowledge/faq.md"]).category == EvolutionCategory.A
    assert classify_change(["tests/test_new.py", "clawbot_monitoring/m.py"]).category == EvolutionCategory.B
    assert classify_change(["clawbot_executive/skills/nav.py"]).category == EvolutionCategory.C
    assert classify_change(["clawbot_safety/clawbot_safety/safety_core.py"]).category == EvolutionCategory.D


def test_classifier_anti_bypass_downgrade_and_self_modification():
    """Anti-contournement : impossible d'abaisser D en A/B/C ni de modifier le classificateur hors D."""
    r1 = classify_change(
        ["docs/readme.md", "clawbot_safety/clawbot_safety/thresholds.py"],
        declared_category=EvolutionCategory.A,
    )
    assert r1.category == EvolutionCategory.D
    assert r1.independent_validation_required is True
    assert r1.downgrade_attempt_blocked is True

    r2 = classify_change(
        ["clawbot_safety/clawbot_safety/evolution_classifier.py"],
        modifies_qualification_mechanism=True,
        declared_category=EvolutionCategory.B,
    )
    assert r2.category == EvolutionCategory.D
    assert r2.downgrade_attempt_blocked is True

    # Chemin inconnu ou vide -> défaut le plus restrictif (D)
    assert classify_change([]).category == EvolutionCategory.D
    assert classify_change(["mystery_binary/foo.so"]).category == EvolutionCategory.D


def test_classifier_indirect_impacts_in_b_and_c_directories():
    """S04 §6 : fichiers dans clawbot_common/, config/, launch/, tests/, ci/, scripts/ impactant D -> D."""
    assert classify_change(["clawbot_common/errors.py"]).category == EvolutionCategory.D
    assert classify_change(["config/arm_poses.yaml"]).category == EvolutionCategory.D
    assert classify_change(["launch/robot_description.launch.py"]).category == EvolutionCategory.D
    assert classify_change(["ci/Dockerfile.ci-e"]).category == EvolutionCategory.D
    assert classify_change(["scripts/gen_capability_auth.py"]).category == EvolutionCategory.D
    assert classify_change(["tests/test_cb021_bdd01_safety_authority.py"]).category == EvolutionCategory.D

    # Impact indirect par graphe de dépendances (ex. utilitaire clawbot_common importé par clawbot_safety)
    dep_graph = {"clawbot_common/time_utils.py": {"clawbot_safety/clawbot_safety/safety_core.py"}}
    res = classify_change(
        ["clawbot_common/time_utils.py"],
        dependency_graph=dep_graph,
        declared_category=EvolutionCategory.B,
    )
    assert res.category == EvolutionCategory.D
    assert res.downgrade_attempt_blocked is True
    assert res.independent_validation_required is True


def test_cb032_urdf_arm_joints_match_arm_controller_yaml():
    """CB-032 : les noms de joints bras + pince dans l'URDF correspondent à arm_controller.yaml."""
    urdf = ET.parse(ROOT / "urdf" / "clawbot_x3plus.urdf").getroot()
    urdf_joints = {j.attrib["name"]: j for j in urdf.findall("joint")}
    for expected in ("arm_joint1", "arm_joint2", "arm_joint3", "arm_joint4", "arm_joint5", "grip_joint"):
        assert expected in urdf_joints
        lim = urdf_joints[expected].find("limit")
        assert lim is not None
        assert float(lim.attrib["lower"]) < float(lim.attrib["upper"])
