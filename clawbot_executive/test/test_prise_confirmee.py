"""Tests unitaires de confirmation de prise (Étape 2 / P5-08) et retry de pose Gazebo."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml

from clawbot_executive.saisie import prise_confirmee

RACINE = Path(__file__).resolve().parents[2]
CONFIG_SIM = RACINE / "clawbot_sim" / "config" / "saisie_sim.yaml"
SCENARIO_PINCE = RACINE / "clawbot_sim" / "scripts" / "scenario_pince.py"


def _charger_seuil_sim() -> tuple[float, float]:
    cfg = yaml.safe_load(CONFIG_SIM.read_text(encoding="utf-8"))
    return float(cfg["seuil_prise_servo6_deg"]), float(cfg["age_max_angle_s"])


def test_config_saisie_sim_declare_seuil_103():
    seuil, age_max = _charger_seuil_sim()
    assert seuil == 103.0
    assert age_max == 1.5


def test_prise_confirmee_avec_balle_et_a_vide():
    seuil, age_max = _charger_seuil_sim()
    for angle in (95, 96, 97, 103):
        assert prise_confirmee(angle, seuil, age_s=0.1, age_max_s=age_max) == "tenu"
    for angle in (104, 109, 149):
        assert prise_confirmee(angle, seuil, age_s=0.1, age_max_s=age_max) == "vide"


def test_angle_absent_perime_ou_invalide_donne_inconnu_jamais_tenu():
    seuil, age_max = _charger_seuil_sim()
    assert prise_confirmee(None, seuil, age_s=0.0, age_max_s=age_max) == "inconnu"
    assert prise_confirmee(96, seuil, age_s=None, age_max_s=age_max) == "inconnu"
    assert prise_confirmee(96, seuil, age_s=1.51, age_max_s=age_max) == "inconnu"
    assert prise_confirmee(96, seuil, age_s=-0.1, age_max_s=age_max) == "inconnu"
    assert prise_confirmee(-1, seuil, age_s=0.0, age_max_s=age_max) == "inconnu"
    assert prise_confirmee(float("nan"), seuil, age_s=0.0, age_max_s=age_max) == "inconnu"


def test_pose_gazebo_reessaie_deux_fois_avant_echec():
    import sys
    import types

    faux = {}
    for nom in ("rclpy", "rclpy.action", "rclpy.node", "control_msgs", "control_msgs.action",
                "trajectory_msgs", "trajectory_msgs.msg"):
        if nom not in sys.modules:
            m = types.ModuleType(nom)
            m.ActionClient = object
            m.Node = object
            m.FollowJointTrajectory = object
            m.JointTrajectoryPoint = object
            faux[nom] = m
            sys.modules[nom] = m
    try:
        spec = importlib.util.spec_from_file_location("scenario_pince_u", SCENARIO_PINCE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for nom in faux:
            sys.modules.pop(nom, None)

    vide = MagicMock(stdout="")
    valide = MagicMock(stdout="Pose [x y z] [r p y]\n  [0.33 0.01 0.14]\n  [0.0 0.0 0.0]\n")

    with patch.object(mod.subprocess, "run", side_effect=[vide, vide, valide]) as mock_run, \
            patch.object(mod.time, "sleep"):
        p = mod.pose("balle_1")
    assert p is not None and abs(p[0][0] - 0.33) < 1e-6
    assert mock_run.call_count == 3

    with patch.object(mod.subprocess, "run", side_effect=[vide, vide, vide]) as mock_run, \
            patch.object(mod.time, "sleep"):
        assert mod.pose("balle_1") is None
    assert mock_run.call_count == 3
