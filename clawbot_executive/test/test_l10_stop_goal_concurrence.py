"""Concurrence `stop` / goal : le stop ne doit jamais prendre ni rendre le bail.

DEC-LAB-14 : `stop` est un contrôle de préemption, pas un goal de mission.

La fenêtre d'observation est rendue déterministe en prenant pour mission un skill qui
**ne sonde pas** l'annulation pendant son attente (`detect_objects` attend une
détection) : le créneau reste donc occupé pendant toute la durée du stop. Avec une
mission qui sort en quelques millisecondes, le test ne mesurerait que la course entre
deux horloges, pas la propriété du code.

Vérifié ici, sur un serveur d'action réel (domaine 98) :

1. un `stop` arrivé pendant une exécution ne prend pas le créneau du goal : `skill_courant`
   reste la mission, la préemption reste visible, le bail reste tenu, et un troisième
   goal est refusé en `CAPABILITY_CONFLICT` (concurrence vivante) ;
2. pendant la préemption, aucune consigne non nulle ne part — y compris celle qu'un
   skill en cours publierait entre deux observations du drapeau ; la consigne nulle
   reste autorisée ;
3. un `stop` sans exécution en cours ne consomme pas le créneau.

Ce fichier mesure le serveur d'action : il ne prouve aucun mouvement.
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
# Journal de bail isolé par processus : la persistance DEC-LAB-14 relirait sinon
# l'état laissé par un test précédent.
BAIL_ISOLE = Path(tempfile.mkdtemp(prefix="bail-l10-")) / "goal_lease.json"

import rclpy  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.node import Node  # noqa: E402

from clawbot_interfaces.action import ExecuteSkill  # noqa: E402

pytestmark = [pytest.mark.req("REQ-EXEC-005"), pytest.mark.req("REQ-EXEC-006")]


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
    serveur = ServeurSkills(registre=REGISTRE, etats=etats, editeur=publieur, demarrer=True,
                            bail_state=BAIL_ISOLE, operator_token="jeton-test")

    client_node = Node("client_concurrence_98")
    client = ActionClient(client_node, ExecuteSkill, "/clawbot/execute_skill")
    assert client.wait_for_server(timeout_sec=20.0), "serveur d'action injoignable"
    yield serveur, client, client_node, publieur

    serveur.destroy_node()
    client_node.destroy_node()


def envoyer(client, nom, params, timeout_s=0.0, attente_s=30.0):
    goal = ExecuteSkill.Goal()
    goal.mission_id = "test-concurrence"
    goal.skill = nom
    goal.params_json = json.dumps(params)
    goal.timeout_s = timeout_s
    futur = client.send_goal_async(goal)
    rclpy.spin_until_future_complete(client._node, futur, timeout_sec=attente_s)
    return futur.result()


def _resultat(noeud, handle, attente_s=30.0):
    futur = handle.get_result_async()
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=attente_s)
    assert futur.done(), "aucun résultat"
    return futur.result().result


def _mission_bloquante(client, attente_s=2.0):
    """Mission qui ne sonde pas la préemption : fenêtre stable pour observer le stop."""
    handle = envoyer(client, "detect_objects",
                     {"camera": "wrist", "timeout_s": attente_s})
    assert handle.accepted
    time.sleep(0.4)
    return handle


def test_stop_ne_prend_pas_le_creneau_de_la_mission(banc):
    serveur, client, noeud, _ = banc
    mission = _mission_bloquante(client)
    assert serveur.skill_courant == "detect_objects"
    assert serveur.bail_etat().phase.value == "ACTIVE", "bail non posé sur la mission"

    stop = envoyer(client, "stop", {})
    assert stop.accepted
    assert _resultat(noeud, stop).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED

    # Le créneau appartient toujours à la mission : le stop n'a fait que demander la
    # préemption. Un créneau écrasé par le stop rendrait `skill_courant` à None (ou à
    # "stop") et effacerait le drapeau que le skill doit encore observer.
    assert serveur.skill_courant == "detect_objects", (
        f"le stop a pris le créneau : skill_courant={serveur.skill_courant!r}")
    assert serveur.preempte() is True, "préemption effacée avant que le skill ne l'observe"
    assert serveur.bail_etat().phase.value != "IDLE", "bail rendu par le stop"

    # Concurrence vivante : code historique attendu par les clients.
    troisieme = envoyer(client, "wait", {"seconds": 0.1})
    assert troisieme.accepted, "refus au transport : le code d'erreur ne serait pas observable"
    resultat = _resultat(noeud, troisieme)
    assert resultat.outcome == ExecuteSkill.Result.OUTCOME_REJECTED, resultat.outcome
    assert resultat.error_code == "CAPABILITY_CONFLICT", resultat.error_code

    # La mission ne sonde pas la préemption : elle va jusqu'à son échéance propre.
    resultat_mission = _resultat(noeud, mission)
    assert resultat_mission.outcome == ExecuteSkill.Result.OUTCOME_FAILED
    assert resultat_mission.error_code == "TIMEOUT", resultat_mission.error_code
    # Bail rendu seulement après le statut terminal observé.
    assert serveur.bail_etat().phase.value == "IDLE"
    assert serveur.preempte() is False


def test_consigne_non_nulle_refusee_pendant_la_preemption(banc):
    serveur, client, noeud, publieur = banc
    mission = _mission_bloquante(client)
    stop = envoyer(client, "stop", {})
    assert _resultat(noeud, stop).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED
    assert serveur.preempte() is True, "préemption non levée : mesure sans objet"

    publieur.messages.clear()
    serveur.publier(0.25, 0.0, 0.0)
    assert publieur.messages == [], "consigne non nulle publiée après préemption"
    serveur.publier(0.0, 0.0, 0.0)
    assert publieur.messages and publieur.messages[-1].linear.x == 0.0

    _resultat(noeud, mission)
    assert serveur.preempte() is False, "drapeau non effacé après la sortie du skill"
    serveur.publier(0.25, 0.0, 0.0)
    assert publieur.messages[-1].linear.x == 0.25, "consigne refusée hors préemption"


def test_stop_sans_execution_ne_consomme_pas_le_creneau(banc):
    serveur, client, noeud, _ = banc
    stop = envoyer(client, "stop", {})
    assert stop.accepted
    assert _resultat(noeud, stop).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED
    assert serveur.skill_courant is None
    assert serveur.bail_etat().phase.value == "IDLE"
    assert serveur.preempte() is False

    # Le goal suivant est admis : le stop n'a laissé ni bail ni drapeau derrière lui.
    suite = envoyer(client, "wait", {"seconds": 0.2})
    assert suite.accepted
    assert _resultat(noeud, suite).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED
    assert serveur.bail_etat().phase.value == "IDLE"
