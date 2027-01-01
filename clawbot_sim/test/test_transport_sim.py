import importlib.util
from pathlib import Path

import pytest
from clawbot_sim.etat_bras_sim import angles_depuis_joints, charger_specs

ROOT = Path(__file__).resolve().parents[2]


def test_pose_transport_deduite_du_mapping():
    f = ROOT/'clawbot_sim/scripts/preparer_transport_sim.py'
    spec = importlib.util.spec_from_file_location('prepare_transport_test', f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mapping = ROOT/'clawbot_arm_controller/config/arm_controller.yaml'
    noms, q, deg = mod.cible_transport(mapping, ROOT/'config/arm_poses.yaml')
    assert len(noms) == len(q) == len(deg) == 6
    assert q[1] == pytest.approx(1.570796, abs=1e-5)
    assert angles_depuis_joints(noms,q,charger_specs(mapping)) == deg
