"""Le rappel d'état de la pince doit vraiment publier la consigne des cinq doigts."""
import pytest

pytest.importorskip("rclpy")

import rclpy  # noqa: E402
from control_msgs.msg import JointTrajectoryControllerState  # noqa: E402

from clawbot_sim.mimic_pince import ETAT_PINCE, RecopiePince  # noqa: E402


@pytest.fixture
def noeud():
    a_nous = not rclpy.ok()          # un autre test peut avoir laissé un contexte ouvert
    if a_nous:
        rclpy.init()
    n = RecopiePince()
    n.envois = []
    n._publication.publish = lambda m: n.envois.append(list(m.data))  # noqa: SLF001
    yield n
    n.destroy_node()
    if a_nous:
        rclpy.shutdown()


def _etat(valeur):
    m = JointTrajectoryControllerState()
    m.joint_names = ["grip_joint"]
    m.reference.positions = [valeur]
    return m


def test_topic_non_obsolete():
    assert ETAT_PINCE.endswith("/controller_state")


def test_les_cinq_doigts_suivent(noeud):
    noeud._table = {"rlink_joint2": -1.0, "rlink_joint3": 1.0, "llink_joint1": -1.0,  # noqa: SLF001
                    "llink_joint2": 1.0, "llink_joint3": -1.0}
    noeud._sur_etat_pince(_etat(-0.5))  # noqa: SLF001
    assert noeud.envois == [[0.5, -0.5, 0.5, -0.5, 0.5]]


def test_avant_la_description_rien_n_est_perdu(noeud):
    noeud._sur_etat_pince(_etat(-0.5))  # noqa: SLF001
    assert noeud.envois == []
    noeud._table = {n: 1.0 for n in noeud._ordre}  # noqa: SLF001
    noeud._sur_etat_pince(_etat(-0.5))  # noqa: SLF001
    assert len(noeud.envois) == 1
