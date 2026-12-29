"""Régressions PACK-003 : résultat ROS par défaut et codes non recensés."""
from types import SimpleNamespace

import pytest
from clawbot_executive.mission import EtatMission, Etape, Issue, Mission
from clawbot_executive.result_contract import interpreter_resultat


def result(outcome=0, payload="{}", code=""):
    return SimpleNamespace(outcome=outcome, result_json=payload, error_code=code, message="")


@pytest.mark.parametrize("status", [0, 1, 2, 3, 5, 6])
def test_statut_ros_non_reussi(status):
    assert not interpreter_resultat(status, result(payload='{"avance_m": 0.3}'), "move_relative").ok


@pytest.mark.parametrize("payload", ["{}", "null", "[]", "{", '{"avance_m": NaN}', '{"avance_m": true}'])
def test_preuve_absente_ou_invalide(payload):
    assert not interpreter_resultat(4, result(payload=payload), "move_relative").ok


def test_succes_structurel_et_non_preuve_physique():
    assert interpreter_resultat(4, result(payload='{"avance_m": 0.3}'), "move_relative").ok
    assert not interpreter_resultat(4, result(99), "wait").ok
    assert not interpreter_resultat(4, result(code="ERREUR"), "wait").ok


def test_code_inconnu_suspend_sans_retry():
    appels = []
    def executer(etape):
        appels.append(etape.skill)
        return Issue(True) if etape.skill == "stop" else Issue(False, "NO_PROGRESS")
    mission = Mission("m", "test", [Etape("move_relative", {"dx_m": 0.3})], executer)
    mission.run()
    assert appels == ["move_relative", "stop"]
    assert mission.etat == EtatMission.WAITING_DECISION
    assert mission.dernier_rapport["error_code"] == "NO_PROGRESS"
    assert mission.dernier_rapport["allowed_decisions"] == ["ABORT"]
    assert not mission.verifier_decision("RETRY_STEP", rationale="test")[0]
    assert mission.decider("ABORT", rationale="test")[0]
