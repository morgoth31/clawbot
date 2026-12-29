"""Libération d'un bail retenu : geste opérateur authentifié (DEC-LAB-14), domaine 98.

Le service `/clawbot/goal_lease/clear` est le seul chemin de libération d'un bail que
le serveur ne peut pas rendre lui-même (exécution inconnue après redémarrage). Trois
propriétés, mesurées sur un serveur d'action réel :

- sans jeton configuré côté serveur, ou avec un jeton faux, la libération est refusée ;
- un demandeur qui n'est pas une identité (`hermes`, `mcp`, `""`) est refusé même avec
  le bon jeton ;
- une exécution engagée interdit la libération : le bail ne se rend pas par-dessus un
  goal en vol.

Le service ne publie aucune consigne : il est vérifié sur le captureur de sortie.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

import pytest

if os.environ.get("ROS_DOMAIN_ID") != "98":
    pytest.skip("tests rclpy : domaine 98 requis", allow_module_level=True)

RACINE = Path(__file__).resolve().parents[2]
REGISTRE = RACINE / "clawbot_executive" / "config" / "skills.yaml"
JETON = "jeton-labo-98"

import rclpy  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.node import Node  # noqa: E402

from clawbot_interfaces.action import ExecuteSkill  # noqa: E402
from clawbot_interfaces.srv import ClearGoalLease  # noqa: E402

pytestmark = [pytest.mark.req("REQ-EXEC-006")]


class PublieurFactice:
    def __init__(self):
        self.messages = []

    def publish(self, message):
        self.messages.append(message)


@pytest.fixture(scope="module")
def banc():
    from clawbot_executive.etats import Etats
    from clawbot_executive.serveur import ServeurSkills

    if not rclpy.ok():
        rclpy.init()
    etats = Etats()
    etats.capacites = {nom: {"name": nom, "state": "ACTIVE"} for nom in (
        "base", "lidar", "wrist_vision", "navigation", "mapping", "detection")}
    etats.safety_state = "ARMED_AUTONOMOUS"
    etats.estop_latched = False
    publieur = PublieurFactice()
    bail = Path(tempfile.mkdtemp(prefix="bail-op-")) / "goal_lease.json"
    serveur = ServeurSkills(registre=REGISTRE, etats=etats, editeur=publieur, demarrer=True,
                            nom="skill_server_bail_98", bail_state=bail, operator_token=JETON)
    noeud = Node("client_bail_98")
    client_bail = noeud.create_client(ClearGoalLease, "/clawbot/goal_lease/clear")
    client_skill = ActionClient(noeud, ExecuteSkill, "/clawbot/execute_skill")
    assert client_bail.wait_for_service(timeout_sec=20.0), "service de bail injoignable"
    assert client_skill.wait_for_server(timeout_sec=20.0), "serveur d'action injoignable"
    yield serveur, noeud, client_bail, client_skill, publieur, bail

    serveur.destroy_node()
    noeud.destroy_node()


def _tenir_le_bail(serveur, identifiant="g-retenu"):
    """Amène le bail à UNCERTAIN sans exécution : état d'un redémarrage."""
    assert serveur._bail.reserve(identifiant) is True
    assert serveur._bail.response(identifiant, accepted=True) is True
    assert serveur._bail.transport_lost(identifiant) is True
    assert serveur.bail_etat().phase.value == "UNCERTAIN"


def _liberer(noeud, client, demandeur, jeton):
    requete = ClearGoalLease.Request()
    requete.requester = demandeur
    requete.auth_token = jeton
    futur = client.call_async(requete)
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=10.0)
    assert futur.done(), "aucune réponse du service de bail"
    return futur.result()


def test_liberation_refusee_sans_jeton(banc):
    serveur, noeud, client, _, _, _ = banc
    _tenir_le_bail(serveur)
    reponse = _liberer(noeud, client, "operateur-labo", "")
    assert reponse.ok is False
    assert "jeton" in reponse.message, reponse.message
    assert serveur.bail_etat().phase.value == "UNCERTAIN", "le bail a été rendu sans jeton"
    serveur._bail.force_idle()


def test_liberation_refusee_avec_jeton_faux(banc):
    serveur, noeud, client, _, _, _ = banc
    _tenir_le_bail(serveur, "g-faux")
    reponse = _liberer(noeud, client, "operateur-labo", "mauvais-jeton")
    assert reponse.ok is False
    assert serveur.bail_etat().phase.value == "UNCERTAIN"
    serveur._bail.force_idle()


@pytest.mark.parametrize("demandeur", ["hermes", "mcp", "s2", "teleop", "llm", ""])
def test_liberation_refusee_pour_un_demandeur_non_identitaire(banc, demandeur):
    serveur, noeud, client, _, _, _ = banc
    _tenir_le_bail(serveur, f"g-{demandeur or 'vide'}")
    reponse = _liberer(noeud, client, demandeur, JETON)
    assert reponse.ok is False, f"demandeur {demandeur!r} accepté"
    assert "demandeur" in reponse.message, reponse.message
    assert serveur.bail_etat().phase.value == "UNCERTAIN"
    serveur._bail.force_idle()


def test_liberation_refusee_pendant_une_execution(banc):
    serveur, noeud, client, client_skill, _, _ = banc
    goal = ExecuteSkill.Goal()
    goal.mission_id = "test-bail"
    goal.skill = "detect_objects"
    goal.params_json = json.dumps({"camera": "wrist", "timeout_s": 1.5})
    futur = client_skill.send_goal_async(goal)
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=20.0)
    handle = futur.result()
    assert handle.accepted
    time.sleep(0.3)
    assert serveur.bail_etat().phase.value == "ACTIVE"

    reponse = _liberer(noeud, client, "operateur-labo", JETON)
    assert reponse.ok is False, "bail rendu alors qu'une exécution est engagée"
    assert "execution" in reponse.message, reponse.message
    assert serveur.bail_etat().phase.value == "ACTIVE"

    resultat = handle.get_result_async()
    rclpy.spin_until_future_complete(noeud, resultat, timeout_sec=20.0)
    assert resultat.done()


def test_liberation_acceptee_avec_jeton_et_sans_consigne(banc):
    serveur, noeud, client, client_skill, publieur, chemin = banc
    _tenir_le_bail(serveur, "g-operateur")
    publieur.messages.clear()

    reponse = _liberer(noeud, client, "operateur-labo", JETON)
    assert reponse.ok is True, reponse.message
    assert serveur.bail_etat().phase.value == "IDLE"
    assert publieur.messages == [], "le service de bail ne publie aucune consigne"
    assert json.loads(chemin.read_text())["phase"] == "IDLE", "journal non remis à IDLE"

    # Le goal suivant est admis : le bail est réellement rendu.
    goal = ExecuteSkill.Goal()
    goal.mission_id = "test-bail-suite"
    goal.skill = "wait"
    goal.params_json = json.dumps({"seconds": 0.2})
    futur = client_skill.send_goal_async(goal)
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=20.0)
    handle = futur.result()
    assert handle.accepted
    resultat = handle.get_result_async()
    rclpy.spin_until_future_complete(noeud, resultat, timeout_sec=20.0)
    assert resultat.done()
