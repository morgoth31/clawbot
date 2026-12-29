"""Révocation de l'autorité S1 pendant un mouvement (DEC-LAB-10/14), domaine 98.

Un skill ne conclut que sur un effet mesuré, et une autorité révoquée n'est pas un
silence : le mouvement doit s'arrêter, la consigne devenir nulle, et le goal échouer
avec un code explicite.

Ce que ce fichier mesure réellement : la chaîne serveur d'action → abonnement
`/safety/state` → boucle du skill → publication sur `/cmd_vel/skill`. La transition de
sûreté est **injectée** sur le topic par un nœud de test (forme du message de S1), et
l'odométrie est publiée par le banc. Ce n'est donc **pas** une preuve de mouvement dans
Gazebo, ni une preuve que le vrai S1 publie ces états : c'est la preuve que le chemin de
révocation côté exécutif fonctionne et refuse de publier.

Deux propriétés :

1. après la révocation, plus aucune consigne non nulle ne part (le serveur refuse aussi
   en défense en profondeur, avec le même prédicat que la boucle) ;
2. le goal échoue en `SAFETY_NOT_ARMED`, le bail est rendu après statut terminal, et un
   goal suivant est admis une fois l'autorité rendue.

Corollaire mesuré au passage : `code_safety` est fail-closed. Un état vide, `UNKNOWN`,
`BOOT_INHIBITED`, `FAULT_LATCHED` ou `MAINTENANCE` refuse le mouvement ; seul
`ARMED_AUTONOMOUS` l'autorise.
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
SERVOS_REPOS = [90, 180, 0, 0, 90, 149]

import rclpy  # noqa: E402
from rclpy.action import ActionClient  # noqa: E402
from rclpy.node import Node  # noqa: E402
from std_msgs.msg import Int32MultiArray, String  # noqa: E402

from clawbot_interfaces.action import ExecuteSkill  # noqa: E402

pytestmark = [pytest.mark.req("REQ-EXEC-003"), pytest.mark.req("REQ-EXEC-006")]


class PublieurFactice:
    """Capture les consignes publiées, avec leur instant."""

    def __init__(self):
        self.messages = []

    def publish(self, message):
        self.messages.append((time.monotonic(), message))

    def non_nulles_apres(self, instant: float):
        return [(t, m) for t, m in self.messages
                if t >= instant and (m.linear.x, m.linear.y, m.angular.z) != (0.0, 0.0, 0.0)]


@pytest.fixture(scope="module")
def banc():
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from clawbot_executive.etats import Etats
    from clawbot_executive.serveur import ServeurSkills

    if not rclpy.ok():
        rclpy.init()
    etats = Etats()
    etats.capacites = {nom: {"name": nom, "state": "ACTIVE"} for nom in (
        "base", "lidar", "wrist_vision", "navigation", "mapping", "detection")}
    etats.safety_state = "ARMED_AUTONOMOUS"
    etats.estop_latched = False
    etats.maj_servo_angles(list(SERVOS_REPOS))
    publieur = PublieurFactice()
    bail = Path(tempfile.mkdtemp(prefix="bail-revocation-")) / "goal_lease.json"
    serveur = ServeurSkills(registre=REGISTRE, etats=etats, editeur=publieur, demarrer=True,
                            nom="skill_server_revocation_98", bail_state=bail,
                            operator_token="jeton-test")

    sources_node = Node("sources_safety_98")
    pub_safety = sources_node.create_publisher(String, "/safety/state", 10)
    pub_odom = sources_node.create_publisher(Odometry, "/odom", 10)
    pub_servo = sources_node.create_publisher(Int32MultiArray, "/arm/servo_angles", 10)

    # Cadence des sources : l'odométrie doit rester fraîche et les angles de servo
    # relus, sinon le skill refuse le mouvement pour une autre raison que la révocation.
    arret = {"valeur": False}

    def _cadence():
        while rclpy.ok() and not arret["valeur"]:
            odom = Odometry()
            odom.pose.pose.position.x = 0.0
            odom.pose.pose.orientation.w = 1.0
            pub_odom.publish(odom)
            angles = Int32MultiArray()
            angles.data = list(SERVOS_REPOS)
            pub_servo.publish(angles)
            time.sleep(0.05)

    import threading

    fil = threading.Thread(target=_cadence, daemon=True)
    fil.start()

    def publier_etat(etat: str):
        message = String()
        message.data = json.dumps({"state": etat, "estop_latched": False,
                                   "protective_stop": None, "reason": "OK"})
        pub_safety.publish(message)

    noeud = Node("client_revocation_98")
    client = ActionClient(noeud, ExecuteSkill, "/clawbot/execute_skill")
    assert client.wait_for_server(timeout_sec=20.0)
    publier_etat("ARMED_AUTONOMOUS")
    time.sleep(0.3)

    yield serveur, client, noeud, publieur, publier_etat

    arret["valeur"] = True
    serveur.destroy_node()
    sources_node.destroy_node()
    noeud.destroy_node()


def _envoyer(noeud, client, skill, params, timeout_s=0.0):
    goal = ExecuteSkill.Goal()
    goal.mission_id = "test-revocation"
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


def test_revocation_pendant_le_mouvement_arrete_et_refuse(banc):
    serveur, client, noeud, publieur, publier_etat = banc
    publier_etat("ARMED_AUTONOMOUS")
    time.sleep(0.2)
    publieur.messages.clear()

    handle = _envoyer(noeud, client, "move_relative", {"dx_m": 0.5, "max_speed_mps": 0.1},
                      timeout_s=10.0)
    assert handle.accepted
    # Le mouvement est effectivement commandé : sans cela, la révocation ne mesurerait
    # que l'absence de mouvement (ODOM_UNAVAILABLE, ARM_NOT_AT_REST…).
    limite = time.monotonic() + 5.0
    while time.monotonic() < limite and not publieur.non_nulles_apres(0.0):
        rclpy.spin_once(noeud, timeout_sec=0.05)
    assert publieur.non_nulles_apres(0.0), (
        "aucune consigne non nulle : le banc ne mesure pas une révocation en mouvement")

    instant_revocation = time.monotonic()
    publier_etat("SAFE_IDLE")          # révocation de l'autorité par S1
    resultat = _resultat(noeud, handle)

    assert resultat.outcome == ExecuteSkill.Result.OUTCOME_FAILED, resultat.outcome
    assert resultat.error_code == "SAFETY_NOT_ARMED", resultat.error_code
    assert publieur.non_nulles_apres(instant_revocation) == [], (
        "consigne non nulle publiée après la révocation")
    assert serveur.bail_etat().phase.value == "IDLE", "bail non rendu après statut terminal"

    # L'autorité rendue, le goal suivant est admis.
    publier_etat("ARMED_AUTONOMOUS")
    time.sleep(0.2)
    suite = _envoyer(noeud, client, "wait", {"seconds": 0.2})
    assert suite.accepted
    assert _resultat(noeud, suite).outcome == ExecuteSkill.Result.OUTCOME_SUCCEEDED


def test_etat_inconnu_vaut_refus_pas_permission(banc):
    """Fail-closed : un état non autorisant publié par S1 bloque la consigne."""
    serveur, client, noeud, publieur, publier_etat = banc
    publier_etat("MAINTENANCE")
    time.sleep(0.2)
    publieur.messages.clear()
    serveur.publier(0.2, 0.0, 0.0)
    assert publieur.messages == [], "un état non autorisant a laissé passer une consigne"
    serveur.publier(0.0, 0.0, 0.0)
    assert publieur.messages, "la consigne nulle doit rester possible"
    publier_etat("ARMED_AUTONOMOUS")
    time.sleep(0.2)
    publieur.messages.clear()
    serveur.publier(0.2, 0.0, 0.0)
    assert publieur.messages, "l'autorité rendue doit rendre la commande possible"
