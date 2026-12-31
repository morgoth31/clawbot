from pathlib import Path
import sys

import pytest

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "clawbot_sim"))
sys.path.insert(0, str(RACINE / "clawbot_arm_controller"))

from clawbot_sim.etat_bras_sim import angles_depuis_joints, charger_specs


@pytest.fixture
def specs():
    return charger_specs(RACINE / "clawbot_arm_controller/config/arm_controller.yaml")


def noms(specs):
    return [s.joint for s in specs]


def test_pose_nulle_ne_devient_pas_repos(specs):
    assert angles_depuis_joints(noms(specs), [0.] * 6, specs) == [90] * 5 + [180]


def test_pose_de_repos_depuis_mesures(specs):
    deg = [90, 180, 0, 0, 90, 149]
    q = [s.to_joint_rad(v) for s, v in zip(specs, deg)]
    assert angles_depuis_joints(noms(specs), q, specs) == deg


def test_ordre_joint_state_indifferent(specs):
    deg = [105, 50, 130, 70, 120, 45]
    q = [s.to_joint_rad(v) for s, v in zip(specs, deg)]
    assert angles_depuis_joints(noms(specs)[::-1], q[::-1], specs) == deg


def test_mesures_roues_et_doigts_ignorees(specs):
    assert angles_depuis_joints(
        noms(specs) + ["wheel", "rlink_joint2"], [0.] * 8, specs) == [90] * 5 + [180]


@pytest.mark.parametrize("q", [float("nan"), float("inf"), -float("inf"), 10., -10.])
def test_mesure_invalide_non_bornee(specs, q):
    assert angles_depuis_joints(noms(specs), [0., 0., q, 0., 0., 0.], specs) == [-1] * 6


def test_joint_absent(specs):
    assert angles_depuis_joints(noms(specs)[:-1], [0.] * 5, specs) == [-1] * 6


def test_taille_incoherente(specs):
    assert angles_depuis_joints(noms(specs), [0.] * 5, specs) == [-1] * 6


def test_joint_duplique(specs):
    assert angles_depuis_joints(noms(specs) + [specs[0].joint], [0.] * 7, specs) == [-1] * 6
