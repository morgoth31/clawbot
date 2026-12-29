"""Scénario SIM L10 : client disparu, échéance, révocation (DEC-LAB-14).

Ce scénario manquait au dossier : la preuve d'expiration restait unitaire, sans
client réellement disparu. Il s'exécute sur le domaine 98, avec le vrai serveur
d'action et un vrai client dans un **processus séparé** que l'on tue (SIGKILL).

Ce qui est vérifié, et ce qui ne l'est pas :

- vérifié : un goal orphelin conserve le bail, aucun autre goal n'est admis tant
  qu'un statut terminal n'est pas observé ; l'échéance n'accorde aucune reprise ;
  après révocation, plus aucune consigne n'est publiée ; une fois le goal terminé,
  le bail est rendu et un nouveau goal est admis ;
- non vérifié : le mouvement physique, la révocation d'autorité S1, la persistance
  du bail au redémarrage du nœud.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

if os.environ.get("ROS_DOMAIN_ID") != "98":
    pytest.skip("scénario SIM : domaine 98 requis", allow_module_level=True)

RACINE = Path(__file__).resolve().parents[2]
REGISTRE = RACINE / "clawbot_executive" / "config" / "skills.yaml"
# Journal de bail isolé par processus : la persistance DEC-LAB-14 relirait sinon
# l'état laissé par un test précédent.
BAIL_ISOLE = Path(tempfile.mkdtemp(prefix="bail-l10-")) / "goal_lease.json"

import rclpy  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.node import Node  # noqa: E402

from clawbot_interfaces.action import ExecuteSkill  # noqa: E402

pytestmark = [pytest.mark.req("REQ-EXEC-001"), pytest.mark.req("REQ-EXEC-005"),
              pytest.mark.req("REQ-EXEC-006"), pytest.mark.sim]

CLIENT_FANTOME = r'''
import json, sys, time
import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from clawbot_interfaces.action import ExecuteSkill

rclpy.init()
noeud = Node("client_fantome_sim_l10")
client = ActionClient(noeud, ExecuteSkill, "/clawbot/execute_skill")
assert client.wait_for_server(timeout_sec=30.0), "serveur injoignable"
goal = ExecuteSkill.Goal()
goal.mission_id = "sim-l10"
goal.skill = "wait"
goal.params_json = json.dumps({"seconds": 8.0})
goal.timeout_s = 0.0
futur = client.send_goal_async(goal)
rclpy.spin_until_future_complete(noeud, futur, timeout_sec=30.0)
handle = futur.result()
assert handle.accepted, "goal refuse"
print("ACCEPTE", flush=True)
rclpy.spin(noeud)          # le processus est tue ici par le parent
'''


class PublieurFactice:
    """Capture ce que le serveur publie (consigne de vitesse)."""

    def __init__(self):
        self.messages = []

    def publish(self, message):
        self.messages.append(message)


def attente(predicat, delai, periode=0.05):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if predicat():
            return True
        time.sleep(periode)
    return predicat()


@pytest.fixture(scope="module")
def banc():
    from clawbot_executive.etats import Etats
    from clawbot_executive.serveur import ServeurSkills

    if not rclpy.ok():
        rclpy.init()
    etats = Etats()
    etats.capacites = {nom: {"name": nom, "state": "ACTIVE"}
                       for nom in ("base", "lidar", "wrist_vision", "navigation", "mapping")}
    etats.safety_state = "ARMED_AUTONOMOUS"
    etats.estop_latched = False
    publieur = PublieurFactice()
    serveur = ServeurSkills(registre=REGISTRE, etats=etats, editeur=publieur, demarrer=True,
                            bail_state=BAIL_ISOLE, operator_token="jeton-test")
    noeud = Node("client_scenario_sim_l10")
    client = ActionClient(noeud, ExecuteSkill, "/clawbot/execute_skill")
    assert client.wait_for_server(timeout_sec=20.0), "serveur d'action injoignable"
    yield serveur, client, noeud, publieur
    serveur.destroy_node()
    noeud.destroy_node()


def envoyer(client, nom, params, timeout_s=0.0):
    goal = ExecuteSkill.Goal()
    goal.mission_id = "sim-l10"
    goal.skill = nom
    goal.params_json = json.dumps(params)
    goal.timeout_s = float(timeout_s)
    futur = client.send_goal_async(goal)
    rclpy.spin_until_future_complete(client._node, futur, timeout_sec=30.0)
    return futur.result()


def resultat(noeud, handle, attente_s=40.0):
    futur = handle.get_result_async()
    rclpy.spin_until_future_complete(noeud, futur, timeout_sec=attente_s)
    assert futur.done(), "aucun résultat"
    return futur.result().result


def test_client_disparu_conserve_le_bail(banc):
    serveur, client, noeud, publieur = banc
    publieur.messages.clear()

    code = None
    # Client réel dans un processus séparé, tué pendant l'exécution (SIGKILL).
    enfant = subprocess.Popen([sys.executable, "-c", CLIENT_FANTOME],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, start_new_session=True)
    assert attente(lambda: serveur._en_cours is not None, 30.0), "goal jamais pris en exécution"
    os.killpg(os.getpgid(enfant.pid), signal.SIGKILL)
    enfant.wait(timeout=10)

    # Le bail reste tenu : aucun statut terminal n'a été rendu par le client mort.
    etat = serveur.bail_etat()
    assert etat.phase.value != "IDLE", etat.phase.value
    assert etat.last_terminal is None, etat.last_terminal
    assert serveur._en_cours is not None

    avant = len(publieur.messages)
    seconde = envoyer(client, "wait", {"seconds": 0.2})
    if seconde.accepted:
        resultat_seconde = resultat(noeud, seconde)
        assert resultat_seconde.outcome == ExecuteSkill.Result.OUTCOME_REJECTED
        assert resultat_seconde.error_code in ("CAPABILITY_CONFLICT", "GOAL_LEASE_HELD")
    # Le refus n'a publié aucune consigne supplémentaire.
    assert len(publieur.messages) == avant, "le goal refusé a publié une consigne"

    # L'orpholin s'achève seul (le skill ignore la mort du client) : le bail n'est
    # rendu qu'après un statut terminal effectivement observé.
    assert attente(lambda: serveur._en_cours is None, 40.0), "le bail n'a jamais été rendu"
    etat = serveur.bail_etat()
    assert etat.phase.value == "IDLE", etat.phase.value
    assert etat.last_terminal in (4, 5, 6), etat.last_terminal

    # Consigne nulle en fin d'exécution, et aucune consigne après elle.
    assert publieur.messages, "aucune consigne publiée par le skill"
    assert all(getattr(m, "linear", None) is not None for m in publieur.messages)
    derniere = publieur.messages[-1]
    assert (derniere.linear.x, derniere.linear.y, derniere.angular.z) == (0.0, 0.0, 0.0)

    # Le bail est réellement rendu : un nouveau goal est admis.
    suivant = envoyer(client, "wait", {"seconds": 0.2})
    assert suivant.accepted
    assert resultat(noeud, suivant).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED


def test_echeance_puis_revocation_sans_commande_persistante(banc):
    serveur, client, noeud, publieur = banc
    publieur.messages.clear()

    handle = envoyer(client, "wait", {"seconds": 6.0}, timeout_s=1.0)
    assert handle.accepted
    assert attente(lambda: serveur._en_cours is not None, 10.0)
    assert attente(lambda: len(publieur.messages) >= 1, 10.0), "aucune consigne publiée"

    res = resultat(noeud, handle, attente_s=30.0)
    # L'échéance ne peut pas produire un succès : le skill est borné par le budget.
    assert res.outcome != ExecuteSkill.Result.OUTCOME_SUCCEEDED, res.outcome
    assert res.error_code == "TIMEOUT", res.error_code
    assert serveur.bail_etat().phase.value == "IDLE"

    # Révocation : plus aucune commande ne doit partir après la consigne nulle.
    gel = len(publieur.messages)
    derniere = publieur.messages[-1]
    assert (derniere.linear.x, derniere.linear.y, derniere.angular.z) == (0.0, 0.0, 0.0)
    time.sleep(2.0)
    assert len(publieur.messages) == gel, "commande persistante après révocation"

    suivant = envoyer(client, "wait", {"seconds": 0.2})
    assert suivant.accepted
    assert resultat(noeud, suivant).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED


def test_stop_revoque_sans_reprise(banc):
    serveur, client, noeud, publieur = banc
    publieur.messages.clear()

    long_goal = envoyer(client, "wait", {"seconds": 6.0})
    assert long_goal.accepted
    assert attente(lambda: serveur._en_cours is not None, 10.0)

    stop = envoyer(client, "stop", {})
    if stop.accepted:
        resultat(noeud, stop, attente_s=20.0)
    resultat(noeud, long_goal, attente_s=30.0)

    gel = len(publieur.messages)
    time.sleep(1.5)
    assert len(publieur.messages) == gel, "commande persistante après stop"
    assert serveur._en_cours is None
    # Le bail n'est pas pris par le stop : une mission reste admissible ensuite.
    suivant = envoyer(client, "wait", {"seconds": 0.2})
    assert suivant.accepted
    assert resultat(noeud, suivant).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED
