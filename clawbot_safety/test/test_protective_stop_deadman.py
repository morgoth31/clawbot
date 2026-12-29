"""DEC-LAB-08 — expiration de l'homme-mort = arrêt protecteur sans reprise automatique.

Décision opérateur (2026-12-29) :
  - une expiration de l'homme-mort pendant une téléop active provoque un ARRÊT
    PROTECTEUR, distinct d'un arrêt d'urgence verrouillé (non verrouillé) ;
  - la mission en cours reste suspendue : aucune ancienne commande ne redevient
    active d'elle-même ;
  - la reprise exige une demande explicite ET la validation des préconditions par S1
    (capteurs sains, aucun verrou actif).

Ces cas sont écrits avant l'implémentation : ils doivent être rouges sur l'autorité
actuelle, qui purge bien les entrées mais laisse une commande de mission fraîche
reprendre la main sans réarmement.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clawbot_safety.safety_core import GlobalState, SafetyAuthority, StopKind  # noqa: E402

JETON = "jeton-de-banc"


def _autorite(mode="autonomous") -> SafetyAuthority:
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.complete_pbit(True)
    a.arm_operator("operator", mode, JETON)
    return a


def _teleop(a: SafetyAuthority, now: float, vx: float = 0.2) -> None:
    a.update_deadman(True, now)
    a.submit_input("teleop", (vx, 0.0, 0.0), now, deadman=True)


def _decision(a: SafetyAuthority, now: float, front: float = 1.0) -> object:
    return a.step(
        now_mono=now, front_m=front, roll=0.0, pitch=0.0, servo2=90.0,
        voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05, age_voltage_s=0.05,
        arm_at_rest=True,
    )


def test_expiration_homme_mort_arrete_la_base_sans_lever_de_verrou():
    a = _autorite("manual")
    t = 1000.0
    _teleop(a, t)
    assert _decision(a, t).cmd == (0.2, 0.0, 0.0)

    # Plus aucun homme-mort : 0,6 s plus tard (au-delà de cmd_timeout_s = 0,5 s)
    d = _decision(a, t + 0.6)
    assert d.cmd == (0.0, 0.0, 0.0)
    assert d.state == GlobalState.SAFE_IDLE
    # Arrêt protecteur : pas un arrêt d'urgence verrouillé
    assert d.estop_latched is False
    assert a.estop_latched is False


def test_la_mission_ne_reprend_pas_delle_meme_apres_arret_protecteur():
    """Une commande de mission fraîche ne doit pas relancer le mouvement."""
    a = _autorite("autonomous")
    t = 1000.0
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)                     # arrêt protecteur

    a.submit_input("nav", (0.3, 0.0, 0.0), t + 0.7)   # la mission continue d'émettre
    d = _decision(a, t + 0.7)
    assert d.cmd == (0.0, 0.0, 0.0), "aucune reprise automatique de mission"
    assert d.source is None
    assert a.resume_required is True


def test_la_teleop_seule_ne_reprend_pas_apres_un_arret_protecteur():
    """Contrat durci (revue externe M1/M2, constat 1) : la reprise est authentifiée.

    La version précédente acceptait qu'un simple flux `/teleop/deadman` +
    `/cmd_vel/teleop` réarme la base depuis `SAFE_IDLE`. N'importe quel nœud du domaine
    pouvait donc faire rouler le robot sans jeton. Désormais : la téléop ne réarme
    jamais, l'opérateur reprend la main par `arm_operator("manual")`.
    """
    a = _autorite("manual")
    t = 1000.0
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)
    assert a.global_state == GlobalState.SAFE_IDLE

    _teleop(a, t + 0.7, vx=0.1)
    d = _decision(a, t + 0.7)
    assert d.cmd == (0.0, 0.0, 0.0), "aucun réarmement par un flux de commande"
    assert a.global_state == GlobalState.SAFE_IDLE

    rep = a.arm_operator("operator", "manual", JETON)
    assert rep.accepted is True, rep.reason
    _teleop(a, t + 0.8, vx=0.1)
    d = _decision(a, t + 0.8)
    assert d.cmd == (0.1, 0.0, 0.0)
    assert d.source == "teleop"


def test_reprise_de_mission_explicite_apres_validation_des_preconditions():
    a = _autorite("autonomous")
    t = 1000.0
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)

    rep = a.resume_mission("operator", sensors_healthy=True, auth_token=JETON)
    assert rep.accepted is True
    assert a.resume_required is False
    assert a.global_state == GlobalState.ARMED_AUTONOMOUS

    a.submit_input("nav", (0.3, 0.0, 0.0), t + 0.8)
    assert _decision(a, t + 0.8).cmd == (0.3, 0.0, 0.0)


def test_reprise_refusee_si_les_preconditions_ne_sont_pas_validees():
    a = _autorite("autonomous")
    t = 1000.0
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)

    rep = a.resume_mission("operator", sensors_healthy=False, auth_token=JETON)
    assert rep.accepted is False
    assert a.resume_required is True
    assert _decision(a, t + 0.9).cmd == (0.0, 0.0, 0.0)


def test_reprise_refusee_sans_jeton_operateur():
    a = _autorite("autonomous")
    t = 1000.0
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)

    rep = a.resume_mission("operator", sensors_healthy=True, auth_token="mauvais")
    assert rep.accepted is False
    assert a.resume_required is True


def test_arret_protecteur_et_arret_urgence_sont_distincts():
    protecteur = _autorite("manual")
    t = 1000.0
    _teleop(protecteur, t)
    _decision(protecteur, t)
    _decision(protecteur, t + 0.6)
    assert protecteur.global_state == GlobalState.SAFE_IDLE
    assert protecteur.estop_latched is False

    urg = _autorite("manual")
    urg.request_stop(StopKind.S0_ESTOP, source="bouton")
    assert urg.global_state == GlobalState.FAULT_LATCHED
    assert urg.estop_latched is True
    # En conduite PUREMENT manuelle, l'arrêt protecteur ne crée AUCUNE suspension :
    # il n'y a pas de mission à reprendre, et exiger une « reprise explicite » bloquait
    # l'armement autonome suivant (constat 4 de la revue externe du 29/12).
    assert protecteur.resume_required is False
    assert protecteur.last_protective_stop_reason.endswith("DEADMAN_EXPIRED")
    # En mission autonome, la suspension existe bien, et elle est armée d'un contexte.
    autonome = _autorite("autonomous")
    _teleop(autonome, t)
    _decision(autonome, t)
    _decision(autonome, t + 0.6)
    assert autonome.resume_required is True
    assert autonome._armed_before_protective is GlobalState.ARMED_AUTONOMOUS
