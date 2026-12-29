"""M1 / M2 — transitions de suspension, abandon et nouvelle session.

Ces cas viennent des deux revues du 29/12 (croisée interne et externe Antigravity) :

  M1  après un désarmement ou une réinitialisation d'arrêt d'urgence survenu pendant une
      suspension, l'opérateur perdait TOUT chemin de reprise : `resume_mission` refusait
      faute de contexte, `arm_autonomous` refusait, `arm_manual` répondait succès mais
      jetait la consigne. Seul un redémarrage du processus rendait la main.

  M2  aucune transition ne clôtait une suspension : ni l'abandon explicite, ni la
      nouvelle session. La suspension restait donc armée sans contexte, ou bloquait le
      réarmement suivant.

Propriétés vérifiées ici : l'invariant `resume_required <=> contexte mémorisé` tient à
chaque transition, et AUCUNE de ces transitions ne fait repartir une mission toute seule.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clawbot_safety.safety_core import GlobalState, SafetyAuthority, StopKind  # noqa: E402

JETON = "jeton-de-banc"


def _autorite(mode: str = "autonomous") -> SafetyAuthority:
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.complete_pbit(True)
    rep = a.arm_operator("operator", mode, JETON)
    assert rep.accepted, rep.reason
    return a


def _teleop(a: SafetyAuthority, now: float, vx: float = 0.2) -> None:
    a.update_deadman(True, now)
    a.submit_input("teleop", (vx, 0.0, 0.0), now, deadman=True)


def _decision(a: SafetyAuthority, now: float):
    return a.step(now_mono=now, front_m=1.0, roll=0.0, pitch=0.0, servo2=90.0,
                  voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05, age_voltage_s=0.05,
                  arm_at_rest=True)


def _suspendre(a: SafetyAuthority, t: float) -> None:
    """Amène l'autorité dans l'état suspendu : mission autonome + perte d'homme-mort."""
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)
    assert a.resume_required is True
    assert a.global_state == GlobalState.SAFE_IDLE


def test_invariant_respecte_apres_suspension():
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    assert a.resume_required == (a._armed_before_protective is not None)
    assert a.protective_stop_reason != ""


def test_a_disarm_pendant_suspension_ne_bloque_pas_la_reprise_manuelle():
    """(a) mission suspendue -> disarm -> arm_manual -> la téléop AGIT réellement."""
    a = _autorite("autonomous")
    t = 1000.0
    _suspendre(a, t)

    rep = a.disarm(source="operator")
    assert rep.accepted is True
    # Abandon explicite : la suspension est close, avec trace.
    assert a.resume_required is False
    assert a._armed_before_protective is None
    assert a.last_suspension_cleared_by == StopKind.OP_STOP.value
    assert a.global_state == GlobalState.SAFE_IDLE

    rep = a.arm_operator("operator", "manual", JETON)
    assert rep.accepted is True, rep.reason
    _teleop(a, t + 1.0, vx=0.12)
    d = _decision(a, t + 1.0)
    assert d.cmd == (0.12, 0.0, 0.0), "la consigne manuelle doit être réellement relayée"
    assert d.source == "teleop"

    # Et l'armement autonome redevient possible : plus aucune suspension fantôme.
    rep = a.arm_operator("operator", "autonomous", JETON)
    assert rep.accepted is True, rep.reason


def test_b_reset_estop_pendant_suspension_ouvre_une_session_neuve():
    """(b) suspension -> verrou S0 -> reset_estop -> manuel et autonome disponibles."""
    a = _autorite("autonomous")
    t = 1000.0
    _suspendre(a, t)

    a.request_stop(StopKind.S0_ESTOP, source="bouton")
    assert a.global_state == GlobalState.FAULT_LATCHED
    # Le verrou remplace la suspension : pas d'état « suspendu sans contexte ».
    assert a.resume_required is False
    assert a.last_protective_stop_reason.startswith("PROTECTIVE_STOP")

    rep = a.reset_estop("operator", hardware_clear=True, sensors_healthy=True,
                        auth_token=JETON)
    assert rep.accepted is True, rep.reason
    assert a.global_state == GlobalState.READY_DISARMED
    assert a.resume_required is False
    # La suspension a déjà été close par le verrou S0 : reset_estop ouvre la session
    # neuve, il n'a plus rien à lever. Les deux motifs sont acceptables, l'important
    # est qu'aucune suspension ne survive à la nouvelle session.
    assert a.last_suspension_cleared_by in (StopKind.S0_ESTOP.value, "reset_estop")

    assert a.arm_operator("operator", "manual", JETON).accepted is True
    _teleop(a, t + 2.0, vx=0.09)
    assert _decision(a, t + 2.0).cmd == (0.09, 0.0, 0.0)


def test_c_manuel_pur_ne_cree_pas_de_suspension():
    """(c) conduite manuelle ordinaire -> relâchement -> disarm -> réarmement possible."""
    a = _autorite("manual")
    t = 1000.0
    _teleop(a, t)
    assert _decision(a, t).cmd == (0.2, 0.0, 0.0)

    d = _decision(a, t + 0.6)          # homme-mort relâché
    assert d.cmd == (0.0, 0.0, 0.0)
    assert a.resume_required is False, "aucune mission à reprendre en manuel"
    assert a.global_state == GlobalState.SAFE_IDLE

    a.disarm(source="operator")
    assert a.resume_required is False
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.arm_operator("operator", "manual", JETON).accepted is True
    assert a.arm_operator("operator", "autonomous", JETON).accepted is True


def test_d_reprise_teleop_exige_un_armement_explicite():
    """(d) suspension -> la téléop ne reprend pas la main toute seule.

    Divergence assumée avec la version précédente de ce fichier, sur exigence de la
    revue externe (constat 1) : un flux `/teleop/deadman` + `/cmd_vel/teleop` ne doit
    jamais réarmer la base. L'opérateur reprend la main par `arm_operator("manual")`,
    transition authentifiée qui clôt la mission suspendue avec trace (`arm_manual`).
    """
    a = _autorite("autonomous")
    t = 1000.0
    _suspendre(a, t)

    _teleop(a, t + 1.0, vx=0.15)
    d = _decision(a, t + 1.0)
    assert d.cmd == (0.0, 0.0, 0.0), "aucun mouvement sans armement explicite"
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.resume_required is True

    rep = a.arm_operator("operator", "manual", JETON)
    assert rep.accepted is True, rep.reason
    assert a.resume_required is False
    assert a.last_suspension_cleared_by == "arm_manual"

    _teleop(a, t + 2.0, vx=0.15)
    assert _decision(a, t + 2.0).cmd == (0.15, 0.0, 0.0)

    rep = a.resume_mission("operator", sensors_healthy=True, auth_token=JETON)
    assert rep.accepted is False
    assert "aucun arret protecteur" in rep.reason

    # Nouvelle session possible sans redémarrage : c'est ça, la correction de M1.
    assert a.arm_operator("operator", "autonomous", JETON).accepted is True


def test_aucune_transition_ne_relance_le_mouvement_toute_seule():
    """Le fil rouge : ni disarm, ni reset, ni pbit ne doivent produire une consigne."""
    for transition in ("disarm", "reset_estop", "complete_pbit"):
        a = _autorite("autonomous")
        t = 1000.0
        _suspendre(a, t)
        if transition == "disarm":
            a.disarm(source="operator")
        elif transition == "reset_estop":
            a.request_stop(StopKind.S0_ESTOP, source="bouton")
            a.reset_estop("operator", hardware_clear=True, sensors_healthy=True,
                          auth_token=JETON)
        else:
            a.complete_pbit(True)
        d = _decision(a, t + 1.0)
        assert d.cmd == (0.0, 0.0, 0.0), f"{transition} ne doit jamais publier de mouvement"
        assert d.state in (GlobalState.SAFE_IDLE, GlobalState.READY_DISARMED)
        assert d.base_speed_zero is True


def test_complete_pbit_refuse_pendant_une_suspension():
    """Un PBIT ne doit pas clore une mission suspendue en silence."""
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    rep = a.complete_pbit(True)
    assert rep.accepted is False
    assert "pbit refuse" in rep.reason
    assert a.resume_required is True, "la suspension reste armée, avec son contexte"
