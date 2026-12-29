"""Chaîne complète en domaine 99 : skill_server + arbitre + base simulée (P08).

On vérifie ce qui sort vraiment : `/cmd_vel/skill` est publié par le skill, l'arbitre
le relaie sur `/cmd_vel_safe`, `fake_base` l'intègre en `/odom`, et le skill mesure
sa distance sur cette odométrie. L'e-stop en cours de route doit arrêter le skill.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

if os.environ.get("ROS_DOMAIN_ID") != "99":
    pytest.skip("test d'intégration : domaine 99 requis", allow_module_level=True)

RACINE = Path(__file__).resolve().parents[2]
for paquet in ("clawbot_safety", "clawbot_sim", "clawbot_executive"):
    sys.path.insert(0, str(RACINE / paquet))

import rclpy  # noqa: E402
from geometry_msgs.msg import Twist  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.parameter import Parameter  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy  # noqa: E402
from std_msgs.msg import Bool, Int32MultiArray, String  # noqa: E402

from clawbot_interfaces.action import ExecuteSkill  # noqa: E402
from clawbot_safety.arbitrator import Arbitrator  # noqa: E402
from clawbot_sim.fake_base import FakeBase  # noqa: E402
from clawbot_sim.fake_inputs import FakeInputs  # noqa: E402

from clawbot_executive.serveur import ServeurSkills  # noqa: E402

REGISTRE = RACINE / "clawbot_executive" / "config" / "skills.yaml"

pytestmark = [pytest.mark.integration, pytest.mark.req("REQ-EXEC-007"),
              pytest.mark.req("REQ-EXEC-004")]



def _bail_isole() -> str:
    """Journal de bail propre à ce processus de test (persistance DEC-LAB-14)."""
    import tempfile
    from pathlib import Path as _Path

    return str(_Path(tempfile.mkdtemp(prefix="bail-lab-")) / "goal_lease.json")

class Banc:
    def __init__(self):
        self.executeur = SingleThreadedExecutor()
        # Jeton opérateur exigé par S1, et armement réel : `code_safety` est
        # fail-closed, donc un arbitre laissé en BOOT_INHIBITED refuse désormais le
        # mouvement (c'est le comportement correct ; l'ancien passage venait d'une
        # liste noire d'états).
        self.jeton = "jeton-banc-integration-0001"
        fichier_jeton = Path(tempfile.mkdtemp(prefix="jeton-s1-")) / "operator_token"
        fichier_jeton.write_text(self.jeton, encoding="utf-8")
        self.arbitre = Arbitrator()
        # `Arbitrator` lit le jeton à la construction : le banc reconstruit son
        # autorité avec un jeton connu des deux extrémités (jamais en désactivant
        # l'authentification), puis déclare le fichier pour les services.
        from clawbot_safety.safety_core import SafetyAuthority

        self.arbitre.set_parameters([Parameter("operator_token_file",
                                               value=str(fichier_jeton))])
        self.arbitre.authority = SafetyAuthority(
            cmd_timeout_s=float(self.arbitre.get_parameter("cmd_timeout_s").value),
            stale_s=float(self.arbitre.get_parameter("stale_s").value),
            operator_token=self.jeton,
            allow_holonomic_unqualified=False)
        self.base = FakeBase()
        self.entrees = FakeInputs()
        self.espion = Node("espion_p08")
        self.cmd_safe: list[Twist] = []
        self.safety: list[dict] = []
        self.espion.create_subscription(Twist, "/cmd_vel_safe",
                                        lambda m: self.cmd_safe.append(m), 10)
        self.espion.create_subscription(String, "/safety/state",
                                        lambda m: self.safety.append(json.loads(m.data)), 10)
        qos_capa = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                              durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub_capa = self.espion.create_publisher(String, "/clawbot/capabilities/state", qos_capa)
        qos_estop = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                               durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub_estop = self.espion.create_publisher(Bool, "/safety/estop", qos_estop)
        # Le pilote réel publie /arm/servo_angles à 10 Hz : sans ce flux, un skill qui
        # déplace la base est refusé ARM_NOT_AT_REST (REQ-ARM-004). On rejoue la pose de
        # repos validée plutôt que de contourner la précondition.
        self.pub_angles = self.espion.create_publisher(
            Int32MultiArray, "/arm/servo_angles", 10)
        for noeud in (self.arbitre, self.base, self.entrees, self.espion):
            self.executeur.add_node(noeud)

        self.serveur = ServeurSkills(registre=REGISTRE, demarrer=True,
                                     bail_state=_bail_isole(), operator_token="jeton-test")
        self.client = ActionClient(self.espion, ExecuteSkill, "/clawbot/execute_skill")

    def armer(self) -> None:
        """Arme S1 : seul `ARMED_AUTONOMOUS` autorise le mouvement (fail-closed)."""
        self.tourner(0.4)                      # capteurs frais, capacités publiées
        rep = self.arbitre.authority.complete_pbit(passed=True)
        assert rep.accepted, rep.reason
        rep = self.arbitre.authority.arm_operator(requester="operator_t0",
                                                 mode="autonomous", auth_token=self.jeton)
        assert rep.accepted, rep.reason
        self.tourner(0.3)
        assert self.arbitre.etat["state"] == "ARMED_AUTONOMOUS", self.arbitre.etat
        assert self.serveur.etats.safety_state == "ARMED_AUTONOMOUS", \
            self.serveur.etats.safety_state

    def publier_capacites(self) -> None:
        message = String()
        message.data = json.dumps({"capabilities": [
            {"name": "base", "state": "ACTIVE", "units": [], "requires": [],
             "conflicts": [], "stale_flows": []},
            {"name": "lidar", "state": "ACTIVE", "units": [], "requires": ["base"],
             "conflicts": [], "stale_flows": []},
        ]})
        self.pub_capa.publish(message)

    def tourner(self, duree_s: float) -> None:
        fin = time.monotonic() + duree_s
        while time.monotonic() < fin:
            self.publier_capacites()
            angles = Int32MultiArray()
            angles.data = [90, 180, 0, 0, 90, 149]        # pose de repos validée (C10)
            self.pub_angles.publish(angles)
            self.executeur.spin_once(timeout_sec=0.02)

    def fermer(self) -> None:
        # Détruire l'éditeur avant les nœuds : un éditeur encore vivant au démontage
        # laisse rclpy signaler « cannot use Destroyable because destruction was
        # requested » après la session, sans rapport avec les tests.
        self.espion.destroy_publisher(self.pub_angles)
        self.serveur.destroy_node()
        for noeud in (self.arbitre, self.base, self.entrees, self.espion):
            noeud.destroy_node()
        self.executeur.shutdown()


@pytest.fixture(scope="module")
def banc():
    if not rclpy.ok():
        rclpy.init()
    banc = Banc()
    assert banc.client.wait_for_server(timeout_sec=20.0), "serveur d'action injoignable"
    banc.tourner(2.0)                       # découverte + capacités ACTIVE
    yield banc
    banc.fermer()


def _envoyer(banc, nom, params, timeout_s=0.0):
    goal = ExecuteSkill.Goal()
    goal.mission_id = "integration"
    goal.skill = nom
    goal.params_json = json.dumps(params)
    goal.timeout_s = timeout_s
    futur = banc.client.send_goal_async(goal)
    attente(banc, futur)
    return futur.result()


def attente(banc, futur, limite_s=45.0):
    fin = time.monotonic() + limite_s
    while not futur.done() and time.monotonic() < fin:
        banc.tourner(0.05)
    assert futur.done(), "futur non résolu"


def _resultat(banc, handle, limite_s=60.0):
    futur = handle.get_result_async()
    attente(banc, futur, limite_s)
    return futur.result()


def test_move_relative_atteint_la_cible(banc):
    banc.armer()
    depart = (banc.base.x, banc.base.y)
    handle = _envoyer(banc, "move_relative", {"dx_m": 0.5, "max_speed_mps": 0.2})
    assert handle.accepted
    resultat = _resultat(banc, handle).result
    distance = ((banc.base.x - depart[0]) ** 2 + (banc.base.y - depart[1]) ** 2) ** 0.5
    assert resultat.outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED, resultat.message
    assert distance == pytest.approx(0.5, abs=0.05), f"distance parcourue {distance:.3f} m"


def test_rotate_atteint_l_angle(banc):
    banc.armer()
    depart = banc.base.yaw
    handle = _envoyer(banc, "rotate", {"angle_rad": 1.5708, "max_speed_rps": 0.8})
    assert handle.accepted
    resultat = _resultat(banc, handle).result
    ecart = banc.base.yaw - depart
    assert resultat.outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED, resultat.message
    assert abs(ecart - 1.5708) < 0.0873, f"rotation {ecart:.3f} rad"   # ±5°


def test_estop_pendant_le_deplacement(banc):
    banc.armer()
    handle = _envoyer(banc, "move_relative", {"dx_m": 1.5, "max_speed_mps": 0.2})
    assert handle.accepted
    banc.tourner(1.0)                       # le robot avance
    assert any(m.linear.x != 0.0 for m in banc.cmd_safe[-20:]), "le skill n'a rien publié"

    banc.pub_estop.publish(Bool(data=True))
    resultat = _resultat(banc, handle).result
    assert resultat.outcome == ExecuteSkill.Result.OUTCOME_FAILED
    assert resultat.error_code == "ESTOP_LATCHED", resultat.error_code
    banc.tourner(0.5)
    assert banc.cmd_safe[-1].linear.x == 0.0 and banc.cmd_safe[-1].angular.z == 0.0
    assert resultat.failure_report_json, "rapport d'échec absent"
