"""Reprise du bail après redémarrage du serveur (DEC-LAB-14), domaine 98.

Un redémarrage n'est ni une terminaison ni une révocation : il ne prouve ni l'arrêt du
robot ni l'absence de mouvement. Le serveur suivant doit donc relire le bail comme
UNCERTAIN, refuser tout goal en `GOAL_LEASE_HELD`, et n'accepter de le rendre que par
le geste opérateur authentifié.

Le test instancie deux serveurs successifs (jamais simultanés) sur le même journal,
avec deux noms de nœud distincts.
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
JETON = "jeton-reprise-98"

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


def _etats():
    from clawbot_executive.etats import Etats

    etats = Etats()
    etats.capacites = {nom: {"name": nom, "state": "ACTIVE"} for nom in (
        "base", "lidar", "wrist_vision", "navigation", "mapping", "detection")}
    etats.safety_state = "ARMED_AUTONOMOUS"
    etats.estop_latched = False
    return etats


def _serveur(chemin, nom):
    from clawbot_executive.serveur import ServeurSkills

    publieur = PublieurFactice()
    serveur = ServeurSkills(registre=REGISTRE, etats=_etats(), editeur=publieur, demarrer=True,
                            nom=nom, bail_state=chemin, operator_token=JETON)
    return serveur, publieur


def _envoyer(noeud, client, skill, params, timeout_s=0.0):
    goal = ExecuteSkill.Goal()
    goal.mission_id = "test-reprise"
    goal.skill = skill
    goal.params_json = json.dumps(params)
    goal.timeout_s = timeout_s
    futur = client.send_goal_async(goal)
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=20.0)
    return futur.result()


def _resultat(noeud, handle, attente_s=30.0):
    futur = handle.get_result_async()
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=attente_s)
    assert futur.done(), "aucun résultat"
    return futur.result().result


def test_reprise_apres_arret_brutal_ne_rend_pas_le_bail():
    if not rclpy.ok():
        rclpy.init()
    chemin = Path(tempfile.mkdtemp(prefix="bail-reprise-")) / "goal_lease.json"
    noeud = Node("client_reprise_98")
    client = ActionClient(noeud, ExecuteSkill, "/clawbot/execute_skill")
    client_bail = noeud.create_client(ClearGoalLease, "/clawbot/goal_lease/clear")

    # 1. Premier serveur : une exécution est engagée (mission qui ne sonde pas la
    #    préemption), puis le processus est arrêté sans statut terminal.
    premier, _ = _serveur(chemin, "skill_server_reprise_a")
    assert client.wait_for_server(timeout_sec=20.0)
    handle = _envoyer(noeud, client, "detect_objects",
                      {"camera": "wrist", "timeout_s": 5.0})
    assert handle.accepted
    time.sleep(0.4)
    assert premier.bail_etat().phase.value == "ACTIVE"
    etat_disque = json.loads(chemin.read_text())
    assert etat_disque["phase"] == "ACTIVE", etat_disque
    premier.destroy_node()                     # arrêt brutal du point de vue du bail

    # 2. Serveur suivant : le bail est relu comme incertain, rien n'est admis.
    second, publieur = _serveur(chemin, "skill_server_reprise_b")
    etat = second.bail_etat()
    assert etat.phase.value == "UNCERTAIN", etat.phase
    assert etat.reprise is True
    assert client.wait_for_server(timeout_sec=20.0)
    goal = _envoyer(noeud, client, "wait", {"seconds": 0.1})
    assert goal.accepted
    resultat = _resultat(noeud, goal)
    assert resultat.outcome == ExecuteSkill.Result.OUTCOME_REJECTED
    assert resultat.error_code == "GOAL_LEASE_HELD", resultat.error_code
    assert publieur.messages == [], "consigne publiée alors que le bail est retenu"

    # 3. Geste opérateur : la libération rend le service sans publier de consigne.
    assert client_bail.wait_for_service(timeout_sec=20.0)
    requete = ClearGoalLease.Request()
    requete.requester = "operateur-labo"
    requete.auth_token = JETON
    futur = client_bail.call_async(requete)
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=10.0)
    assert futur.result().ok is True, futur.result().message
    assert second.bail_etat().phase.value == "IDLE"
    assert publieur.messages == []

    suite = _envoyer(noeud, client, "wait", {"seconds": 0.2})
    assert suite.accepted
    assert _resultat(noeud, suite).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED
    assert second.bail_etat().phase.value == "IDLE"

    second.destroy_node()
    noeud.destroy_node()
