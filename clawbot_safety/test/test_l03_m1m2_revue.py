"""M1/M2 — correctifs de la revue externe Neon (constats 1 à 8).

Chaque cas correspond à un constat nommé de `docs/revues/REVUE_M1M2_AGY_001.md`.
Ce fichier est la contre-épreuve : il échoue sur la version rejetée (commit `3c0d03b`),
où la téléop réarmait sans jeton, où `arm_operator` ignorait `resume_required`, et où
le relâchement d'homme-mort ne suspendait pas la mission.

Propriétés tenues ici, toutes vérifiables sans ROS :

  C1  aucun flux de commande n'arme le robot ; l'armement exige `arm_operator` + jeton.
  C2  l'armement autonome est refusé pendant une suspension (pas d'état zombie).
  C3  le relâchement explicite d'homme-mort suspend la mission comme son expiration.
  C4  `resume_mission` n'accepte que SAFE_IDLE suspendu, sans cible de repli.
  C5  `complete_pbit` contrôle l'état avant la branche d'échec et ne verrouille pas
      une mission en cours.
  C6  toute la boucle passe par le même verrou ; une consigne non finie suspend.
  C7  un âge négatif est une péremption.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clawbot_safety.safety_core import GlobalState, SafetyAuthority  # noqa: E402
from clawbot_safety.thresholds import is_stale  # noqa: E402

JETON = "jeton-de-banc"


def _autorite(mode: str = "autonomous") -> SafetyAuthority:
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    assert a.complete_pbit(True).accepted
    assert a.arm_operator("operator", mode, JETON).accepted
    return a


def _teleop(a: SafetyAuthority, now: float, vx: float = 0.2) -> None:
    a.update_deadman(True, now)
    a.submit_input("teleop", (vx, 0.0, 0.0), now, deadman=True)


def _decision(a: SafetyAuthority, now: float):
    return a.step(now_mono=now, front_m=1.0, roll=0.0, pitch=0.0, servo2=90.0,
                  voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05, age_voltage_s=0.05,
                  arm_at_rest=True)


def _suspendre(a: SafetyAuthority, t: float) -> None:
    _teleop(a, t)
    _decision(a, t)
    _decision(a, t + 0.6)          # expiration de l'homme-mort
    assert a.resume_required is True
    assert a.global_state == GlobalState.SAFE_IDLE


# ── C1 : aucun réarmement implicite par un flux de commande ──────────────────
def test_c1_la_teleop_ne_rearme_pas_depuis_ready_disarmed():
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.complete_pbit(True)
    assert a.global_state == GlobalState.READY_DISARMED
    t = 1000.0
    _teleop(a, t)
    d = _decision(a, t)
    assert d.cmd == (0.0, 0.0, 0.0), "un flux téléop ne doit jamais faire rouler la base"
    assert a.global_state == GlobalState.READY_DISARMED


def test_c1_la_teleop_ne_rearme_pas_apres_un_desarmement():
    a = _autorite("manual")
    t = 1000.0
    _teleop(a, t)
    assert _decision(a, t).cmd == (0.2, 0.0, 0.0)
    a.disarm(source="operator")
    assert a.global_state == GlobalState.SAFE_IDLE
    # Un nœud quelconque du domaine publie gâchette + vitesse : rien ne doit bouger.
    _teleop(a, t + 1.0, vx=-0.1)
    d = _decision(a, t + 1.0)
    assert d.cmd == (0.0, 0.0, 0.0)
    assert a.global_state == GlobalState.SAFE_IDLE
    # Et l'armement explicite reste disponible, avec jeton.
    assert a.arm_operator("operator", "manual", JETON).accepted is True


def test_c1_sans_jeton_aucun_armement():
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.complete_pbit(True)
    assert a.arm_operator("operator", "manual", None).accepted is False
    assert a.arm_operator("hermes", "autonomous", JETON).accepted is False


# ── C2 : pas d'état « armé et suspendu » ────────────────────────────────────
def test_c2_armement_autonome_refuse_pendant_une_suspension():
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    rep = a.arm_operator("operator", "autonomous", JETON)
    assert rep.accepted is False
    assert "reprise explicite" in rep.reason
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.resume_required is True


def test_c2_armement_manuel_pendant_suspension_clot_la_mission_avec_trace():
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    rep = a.arm_operator("operator", "manual", JETON)
    assert rep.accepted is True, rep.reason
    assert a.global_state == GlobalState.ARMED_MANUAL
    assert a.resume_required is False
    assert a.last_suspension_cleared_by == "arm_manual"
    # La reprise de l'ancienne mission n'est plus possible : elle est close.
    rep = a.resume_mission("operator", sensors_healthy=True, auth_token=JETON)
    assert rep.accepted is False
    assert "aucun arret protecteur" in rep.reason


# ── C3 : relâchement explicite = arrêt protecteur ───────────────────────────
def test_c3_relachement_homme_mort_en_autonome_suspend_la_mission():
    a = _autorite("autonomous")
    t = 1000.0
    _teleop(a, t)
    assert _decision(a, t).cmd == (0.2, 0.0, 0.0)
    a.update_deadman(False, t + 0.1)
    assert a.resume_required is True, "un relâchement explicite doit exiger une reprise"
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.protective_stop_reason.endswith("DEADMAN_RELEASED")
    d = _decision(a, t + 0.2)
    assert d.cmd == (0.0, 0.0, 0.0)


def test_c3_relachement_sans_intervention_teleop_n_interrompt_pas_la_mission():
    a = _autorite("autonomous")
    t = 1000.0
    a.submit_input("nav", (0.1, 0.0, 0.0), t)
    assert _decision(a, t).cmd == (0.1, 0.0, 0.0)
    a.update_deadman(False, t + 0.1)      # gâchette jamais tenue
    assert a.resume_required is False
    assert a.global_state == GlobalState.ARMED_AUTONOMOUS


# ── C4 : reprise explicite, sans état deviné ────────────────────────────────
def test_c4_reprise_acceptee_depuis_safe_idle_suspendu():
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    rep = a.resume_mission("operator", sensors_healthy=True, auth_token=JETON)
    assert rep.accepted is True, rep.reason
    assert a.global_state == GlobalState.ARMED_AUTONOMOUS
    assert a.resume_required is False
    assert a.last_suspension_cleared_by == "resume_mission"


def test_c4_reprise_refusee_hors_safe_idle():
    a = _autorite("autonomous")
    a.resume_required = True
    a._armed_before_protective = GlobalState.ARMED_AUTONOMOUS
    a.global_state = GlobalState.ARMED_MANUAL
    rep = a.resume_mission("operator", sensors_healthy=True, auth_token=JETON)
    assert rep.accepted is False
    assert "SAFE_IDLE attendu" in rep.reason
    assert a.global_state == GlobalState.ARMED_MANUAL


def test_c4_reprise_refusee_si_capteurs_non_sains_ou_sans_jeton():
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    assert a.resume_mission("operator", sensors_healthy=False, auth_token=JETON).accepted is False
    assert a.resume_mission("operator", sensors_healthy=True, auth_token=None).accepted is False
    assert a.resume_required is True


# ── C5 : PBIT et états autorisés ─────────────────────────────────────────────
def test_c5_pbit_echoue_en_mission_est_refuse_et_ne_verrouille_rien():
    a = _autorite("autonomous")
    t = 1000.0
    rep = a.complete_pbit(False, "capteur muet")
    assert rep.accepted is False
    assert a.estop_latched is False
    assert a.global_state == GlobalState.ARMED_AUTONOMOUS
    a.submit_input("nav", (0.1, 0.0, 0.0), t)
    assert _decision(a, t).cmd == (0.1, 0.0, 0.0), "la mission ne doit pas être interrompue"


def test_c5_pbit_accepte_en_self_test_et_safe_idle_non_suspendu():
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.global_state = GlobalState.SELF_TEST
    assert a.complete_pbit(True).accepted is True
    assert a.global_state == GlobalState.READY_DISARMED
    a.arm_operator("operator", "manual", JETON)
    a.disarm(source="operator")
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.complete_pbit(True).accepted is True


def test_c5_pbit_refuse_pendant_une_suspension_sans_la_clore():
    a = _autorite("autonomous")
    _suspendre(a, 1000.0)
    rep = a.complete_pbit(True)
    assert rep.accepted is False
    assert a.resume_required is True
    assert a._armed_before_protective is not None


def test_c5_pbit_echoue_apres_une_suspension_leve_la_suspension_sous_le_verrou():
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.global_state = GlobalState.SAFE_IDLE      # état autorisé, sans suspension
    rep = a.complete_pbit(False, "autotest")
    assert rep.accepted is False
    assert a.global_state == GlobalState.FAULT_LATCHED
    assert a.estop_latched is True
    assert a.resume_required is False, "le verrou remplace la suspension"


# ── C6 : verrou unique, refus explicite de la consigne non finie ────────────
def test_c6_consigne_non_finie_suspend_la_mission():
    a = _autorite("autonomous")
    t = 1000.0
    a.submit_input("nav", (float("nan"), 0.0, 0.0), t)
    d = _decision(a, t)
    assert d.cmd == (0.0, 0.0, 0.0)
    assert d.reason == "NON_FINITE_CMD"
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.resume_required is True


def test_c6_refus_en_manuel_laisse_la_cause_visible_et_ne_rearme_pas():
    a = _autorite("manual")
    t = 1000.0
    _teleop(a, t, vx=-0.2)            # marche arrière non qualifiée
    d = _decision(a, t)
    assert d.cmd == (0.0, 0.0, 0.0)
    assert a.global_state == GlobalState.SAFE_IDLE
    assert a.protective_stop_reason == "HOLONOMIC_UNQUALIFIED_DIR"
    # Pas d'oscillation : le tick suivant ne réarme pas, la gâchette restant tenue.
    a.update_deadman(True, t + 0.05)
    a.submit_input("teleop", (-0.2, 0.0, 0.0), t + 0.05, deadman=True)
    d2 = _decision(a, t + 0.05)
    assert d2.cmd == (0.0, 0.0, 0.0)
    assert d2.state == GlobalState.SAFE_IDLE


def test_c6_etat_coherent_sous_concurrence():
    a = _autorite("autonomous")
    arret = threading.Event()
    erreurs = []

    def producteur(nom: str):
        try:
            for i in range(300):
                a.submit_input(nom, (0.05, 0.0, 0.0), 1000.0 + i * 0.001)
                a.update_deadman(True, 1000.0 + i * 0.001)
        except Exception as exc:                     # noqa: BLE001
            erreurs.append(exc)

    def arbitre():
        try:
            for i in range(300):
                a.step(now_mono=1000.0 + i * 0.001, front_m=1.0, roll=0.0, pitch=0.0,
                       servo2=90.0, voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05,
                       age_voltage_s=0.05, arm_at_rest=True)
        except Exception as exc:                     # noqa: BLE001
            erreurs.append(exc)
        finally:
            arret.set()

    fils = [threading.Thread(target=producteur, args=("nav",)),
            threading.Thread(target=producteur, args=("skill",)),
            threading.Thread(target=arbitre)]
    for f in fils:
        f.start()
    for f in fils:
        f.join(timeout=10.0)
    assert arret.is_set()
    assert erreurs == []
    assert a.resume_required == (a._armed_before_protective is not None)


# ── C7 : âge négatif = péremption ────────────────────────────────────────────
def test_c7_age_negatif_est_une_peremption():
    assert is_stale(-0.001, 2.0) is True
    assert is_stale(-5.0, 2.0) is True
    assert is_stale(0.5, 2.0) is False


@pytest.mark.parametrize("etat", [
    GlobalState.BOOT_INHIBITED,
    GlobalState.READY_DISARMED,
    GlobalState.SAFE_IDLE,
    GlobalState.FAULT_LATCHED,
])
def test_c8_invariant_verifie_dans_tous_les_etats(etat):
    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token=JETON)
    a.global_state = etat
    a._assert_suspension_invariant()          # ne lève pas : cohérent par construction
    assert a.resume_required is False
