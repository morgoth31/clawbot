"""P2-01 — le hold, la réservation du bras et l'exclusivité base/bras.

Ces tests sont purs : ni ROS, ni Gazebo, ni robot. Ils décrivent le contrat validé le
2027-01-01 et échouent sur le code d'avant.
"""
import math

from clawbot_safety.interlock import (BaseArmInterlock, Mesures, PERMIS_AUTONOME,
                                      PERMIS_BLOQUE, MOTIF_ESTOP, MOTIF_FAULT,
                                      MOTIF_MESURE, PERMIS_VALIDITE_S)
from clawbot_safety.safety_core import GlobalState, SafetyAuthority


def mesures_fraiches(**remplacements):
    base = dict(age_odom_s=0.05, age_scan_s=0.1, age_imu_s=0.05, age_voltage_s=0.2,
                age_arm_s=0.1)
    base.update(remplacements)
    return Mesures(**base)


def interlock_pret():
    """Interlock avec base immobile depuis longtemps et bras en transport au repos."""
    il = BaseArmInterlock()
    il.observe_base(0.0, 0.0)
    il.observe_bras(en_transport=True, actif=False, t=0.0)
    return il


# --- 1. La contradiction : le désarmement n'est pas un hold ---------------------------------
def test_le_hold_n_est_pas_le_desarmement():
    """Désarmé, mesures fraîches : `hold` est faux.

    Sur le code d'avant, `/safety/hold` valait `decision.reason != "OK"` ; en READY_DISARMED
    la raison vaut « READY_DISARMED », donc le hold était publié vrai et
    `arm_trajectory_server` abandonnait avant tout armement.
    """
    il = interlock_pret()
    d = il.decision(1.0, mesures_fraiches(), estop_latche=False,
                    etat=GlobalState.READY_DISARMED.value)
    assert d.hold is False, "être désarmé n'est pas un hold"


def test_l_ancienne_regle_publiat_un_hold_desarme():
    """Preuve du défaut : la règle d'avant, appliquée au même état, publiait hold = vrai."""
    autorite = SafetyAuthority()
    autorite.complete_pbit(passed=True)
    decision = autorite.step(now_mono=1.0, front_m=5.0, roll=0.0, pitch=0.0, servo2=90.0,
                             voltage_v=12.0, age_scan_s=0.1, age_imu_s=0.1,
                             age_voltage_s=0.1, arm_at_rest=True)
    ancien_hold = decision.reason != "OK"          # règle d'arbitrator.py:359 avant P2-01
    assert decision.state == GlobalState.READY_DISARMED
    assert ancien_hold is True, "l'ancienne règle publiait bien un hold alors que rien n'est cassé"
    il = interlock_pret()
    nouveau = il.decision(1.0, mesures_fraiches(), estop_latche=False, etat=decision.state.value)
    assert nouveau.hold is False


# --- 2. Le hold, et lui seul ----------------------------------------------------------------
def test_hold_sur_arret_d_urgence():
    d = interlock_pret().decision(1.0, mesures_fraiches(), estop_latche=True,
                                  etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.hold is True and d.motif_hold == MOTIF_ESTOP
    assert d.permis_base == PERMIS_BLOQUE


def test_hold_sur_defaut_latche():
    d = interlock_pret().decision(1.0, mesures_fraiches(), estop_latche=False,
                                  etat=GlobalState.FAULT_LATCHED.value)
    assert d.hold is True and d.motif_hold == MOTIF_FAULT


def test_hold_sur_mesure_indispensable_perimee():
    d = interlock_pret().decision(1.0, mesures_fraiches(age_scan_s=9.0), estop_latche=False,
                                  etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.hold is True and d.motif_hold == MOTIF_MESURE
    assert "scan" in d.motif


def test_hold_si_angles_du_bras_perimes():
    """Les angles du bras sont une mesure indispensable : sans eux, `arm_guard` ne peut rien
    juger, et le bras doit être tenu."""
    d = interlock_pret().decision(1.0, mesures_fraiches(age_arm_s=None), estop_latche=False,
                                  etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.hold is True and "arm" in d.motif


# --- 3. Réservation du bras ----------------------------------------------------------------
def test_reservation_accordee_si_base_immobile_depuis_0_5_s():
    il = interlock_pret()
    # Le bras quitte sa position de transport : c'est la demande de réservation.
    il.observe_bras(en_transport=False, actif=True, t=0.4)
    d = il.decision(0.4, mesures_fraiches(), estop_latche=False,
                    etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.reservation_bras is False, "0,4 s d'immobilité ne suffit pas"
    d = il.decision(0.6, mesures_fraiches(), estop_latche=False,
                    etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.reservation_bras is True
    assert d.permis_base == PERMIS_BLOQUE, "la base ne peut pas bouger pendant la réservation"
    assert d.hold is False, "réserver le bras n'est pas un hold"


def test_pas_de_reservation_si_la_base_bouge():
    il = BaseArmInterlock()
    il.observe_base(0.05, 0.0)          # 5 cm/s : la base roule
    il.observe_bras(en_transport=True, actif=False, t=0.0)
    il.observe_bras(en_transport=False, actif=True, t=1.0)   # le bras sort du transport
    d = il.decision(3.0, mesures_fraiches(), estop_latche=False,
                    etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.reservation_bras is False
    assert d.base_speed_zero is False


def test_fin_de_reservation_quand_le_bras_revient_en_transport_et_inactif():
    il = interlock_pret()
    il.observe_bras(en_transport=False, actif=True, t=0.4)
    il.decision(0.6, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    assert il.reservation is True
    il.observe_bras(en_transport=False, actif=True, t=1.0)     # le bras travaille
    d = il.decision(1.2, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    assert d.reservation_bras is True and d.permis_base == PERMIS_BLOQUE
    il.observe_bras(en_transport=True, actif=False, t=2.0)     # revenu en transport
    il.decision(2.1, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    d = il.decision(2.7, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    assert d.reservation_bras is False
    assert d.permis_base == PERMIS_AUTONOME
    assert d.invalider_commandes_base is True, "la base ne doit pas repartir sur l'ancienne consigne"


def test_base_bloquee_des_que_le_bras_sort_du_transport():
    """Entre la sortie du transport et l'accord de la réservation (0,5 s d'immobilité), la
    base est bloquée : on ne roule pas avec un bras déployé, même sans réservation."""
    il = BaseArmInterlock()
    il.observe_base(0.0, 0.0)
    il.observe_bras(en_transport=True, actif=False, t=0.0)
    assert il.decision(0.4, mesures_fraiches(), False,
                       GlobalState.ARMED_AUTONOMOUS.value).permis_base == PERMIS_AUTONOME
    il.observe_bras(en_transport=False, actif=True, t=0.45)   # bras déployé
    d = il.decision(0.46, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    assert d.reservation_bras is False, "0,46 s d'immobilité ne suffit pas pour réserver"
    assert d.permis_base == PERMIS_BLOQUE, "bras déployé : la base n'a rien à faire"


# --- 4. Arrêt d'urgence pendant chaque phase -----------------------------------------------
def test_arret_d_urgence_pendant_la_reservation():
    il = interlock_pret()
    il.observe_bras(en_transport=False, actif=True, t=0.4)
    assert il.decision(0.6, mesures_fraiches(), False,
                        GlobalState.ARMED_AUTONOMOUS.value).reservation_bras is True
    d = il.decision(0.7, mesures_fraiches(), estop_latche=True,
                    etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.hold is True and d.reservation_bras is False and d.permis_base == PERMIS_BLOQUE


def test_arret_d_urgence_pendant_le_mouvement_de_base():
    il = BaseArmInterlock()
    il.observe_base(0.10, 0.0)
    il.observe_bras(en_transport=True, actif=False, t=0.0)
    assert il.decision(0.5, mesures_fraiches(), False,
                       GlobalState.ARMED_AUTONOMOUS.value).permis_base == PERMIS_AUTONOME
    d = il.decision(0.6, mesures_fraiches(), estop_latche=True,
                    etat=GlobalState.ARMED_AUTONOMOUS.value)
    assert d.hold is True and d.permis_base == PERMIS_BLOQUE


# --- 5. La base ne bouge pas sur une mesure inventée --------------------------------------
def test_base_speed_zero_vient_de_l_odometrie_pas_de_la_consigne():
    il = BaseArmInterlock()
    il.observe_base(0.20, 0.0)          # la mesure dit 20 cm/s
    d = il.decision(0.1, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    assert d.base_speed_zero is False, "aucune consigne ne peut rendre la base « à l'arrêt »"
    il.observe_base(0.0, 0.2)
    d = il.decision(0.3, mesures_fraiches(), False, GlobalState.ARMED_AUTONOMOUS.value)
    assert d.base_speed_zero is True


# --- 6. Absence de jeton -------------------------------------------------------------------
def test_sans_jeton_tout_armement_est_refuse(tmp_path):
    """P2-01 : sans fichier de jeton, le nœud refuse d'armer. Aujourd'hui, l'absence de jeton
    configuré vaut « pas d'authentification requise » — un fail-open."""
    autorite = SafetyAuthority(jeton_obligatoire=True)
    autorite.complete_pbit(passed=True)
    reponse = autorite.arm_operator("operateur", "autonomous", auth_token=None)
    assert reponse.accepted is False
    assert "jeton" in reponse.reason
    assert autorite.global_state == GlobalState.READY_DISARMED


def test_jeton_invalide_refuse():
    autorite = SafetyAuthority(operator_token="le-bon")
    autorite.complete_pbit(passed=True)
    reponse = autorite.arm_operator("operateur", "autonomous", auth_token="le-mauvais")
    assert reponse.accepted is False
    assert autorite.global_state == GlobalState.READY_DISARMED


# --- 7. Manette relâchée -------------------------------------------------------------------
def test_manette_relachee_bloque_le_permis_manuel():
    autorite = SafetyAuthority(operator_token="jeton")
    autorite.complete_pbit(passed=True)
    autorite.arm_operator("operateur", "manual", auth_token="jeton")
    assert autorite.permis_reflexe(arm_at_rest=True, now_mono=10.0) == PERMIS_BLOQUE
    autorite.update_deadman(True, now_mono=10.0)
    assert autorite.permis_reflexe(arm_at_rest=True, now_mono=10.1) == "manual"
    # Bouton relâché : le permis retombe, sans attendre.
    autorite.update_deadman(False, now_mono=10.2)
    assert autorite.permis_reflexe(arm_at_rest=True, now_mono=10.3) == PERMIS_BLOQUE


def test_validite_du_permis_est_de_250_ms():
    assert math.isclose(PERMIS_VALIDITE_S, 0.25)
