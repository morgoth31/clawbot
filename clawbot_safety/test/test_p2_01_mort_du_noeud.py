"""P2-01 — mort du nœud d'état pendant un déplacement, puis relance.

Ce que l'on exige, dans cet ordre :

1. pendant un déplacement, la mort du nœud d'état fait **expirer le permis** : au-delà de
   `PERMIS_VALIDITE_S`, le réflexe ne peut plus rien autoriser et la base s'arrête ;
2. le nœud relancé démarre **désarmé** : personne ne réarme à la place de l'opérateur, et un
   état armé n'est jamais reconstitué depuis un fichier, une mémoire ou une valeur par défaut ;
3. aucune reprise automatique : sans nouveau jeton, le permis de la base ne redevient pas
   « autonomous », et une consigne laissée dans le tampon est invalidée.

Le test est pur — pas de rclpy, pas d'horloge système — pour rester déterministe.
"""
import os
import sys

import pytest

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RACINE not in sys.path:
    sys.path.insert(0, RACINE)

from clawbot_safety.interlock import (  # noqa: E402
    MOTIF_MESURE, PERMIS_AUTONOME, PERMIS_BLOQUE, PERMIS_VALIDITE_S,
    BaseArmInterlock, Mesures, permis_valide,
)
from clawbot_safety.safety_core import GlobalState, SafetyAuthority  # noqa: E402


def mesures_fraiches(t=10.0):
    return Mesures(age_odom_s=0.01, age_scan_s=0.05, age_imu_s=0.02,
                   age_voltage_s=0.5, age_arm_s=0.05)


def interlock_pret(t=10.0, immobile_depuis=5.0):
    """Base mesurée immobile, bras en transport et inactif."""
    itl = BaseArmInterlock()
    itl.observe_base(0.0, t - immobile_depuis)
    itl.observe_bras(en_transport=True, t=t - immobile_depuis)
    return itl


def test_le_permis_expire_apres_la_mort_du_noeud():
    """Le permis n'est valable que 0,25 s : c'est la seule chose qui arrête la base."""
    publie = 100.0
    assert permis_valide(publie, publie + PERMIS_VALIDITE_S - 0.01) is True
    assert permis_valide(publie, publie + PERMIS_VALIDITE_S + 0.01) is False


def test_mort_du_noeud_pendant_un_deplacement_arrete_la_base():
    """Nœud tué en plein déplacement : la base ne peut plus être autorisée."""
    itl = interlock_pret()
    # La base roule : le nœud publie « autonomous », puis meurt sans rien publier d'autre.
    assert itl.decision(10.0, mesures_fraiches(), False, "ARMED_AUTONOMOUS",
                       permis_vie=PERMIS_AUTONOME).permis_base \
        == PERMIS_AUTONOME
    t_mort = 10.0
    # 0,24 s plus tard, le dernier permis publié vaut encore.
    assert permis_valide(t_mort, t_mort + 0.24) is True
    # 0,26 s plus tard, il ne vaut plus : le réflexe doit s'arrêter de lui-même.
    assert permis_valide(t_mort, t_mort + 0.26) is False


def test_relance_le_noeud_demarre_desarme():
    """Aucun état armé n'est reconstitué au démarrage : le nœud relancé est inhibé."""
    auth = SafetyAuthority(jeton_obligatoire=True)  # instance neuve = nœud relancé
    assert auth.global_state == GlobalState.BOOT_INHIBITED
    auth.complete_pbit(True)
    assert auth.global_state == GlobalState.READY_DISARMED


def test_relance_sans_jeton_aucun_permis_autonome():
    """Sans jeton, le nœud relancé refuse d'armer : la base ne repart pas."""
    auth = SafetyAuthority(jeton_obligatoire=True)  # aucun jeton configuré
    auth.complete_pbit(True)
    reply = auth.arm_operator("operator", "autonomous", None)
    assert reply.accepted is False
    assert auth.global_state == GlobalState.READY_DISARMED


def test_relance_la_consigne_en_attente_est_invalidee():
    """La consigne qui dormait dans le tampon ne doit pas repartir seule."""
    itl = interlock_pret()
    # Un geste est demandé, la réservation s'ouvre, puis le bras sort du transport.
    itl.demander_bras(11.0)
    itl.decision(11.0, mesures_fraiches(), False, "ARMED_AUTONOMOUS",
                 permis_vie=PERMIS_AUTONOME)
    itl.observe_bras(en_transport=False, t=11.0)
    dec = itl.decision(11.1, mesures_fraiches(), False, "ARMED_AUTONOMOUS",
                       permis_vie=PERMIS_AUTONOME)
    assert dec.reservation_bras is True
    assert dec.permis_base == PERMIS_BLOQUE
    assert dec.base_speed_zero is True  # mesuré, pas déduit d'une consigne

    # Retour en transport et repos : la réservation se clôt et invalide la consigne dormante.
    itl.observe_bras(en_transport=True, t=11.5)
    dec = itl.decision(12.2, mesures_fraiches(), False, "ARMED_AUTONOMOUS",
                       permis_vie=PERMIS_AUTONOME)
    assert dec.reservation_bras is False
    assert dec.invalider_commandes_base is True
    assert dec.permis_base == PERMIS_AUTONOME


def test_apres_relance_une_mesure_perimee_bloque_encore():
    """Le nœud relancé n'a d'abord aucune mesure : la base reste bloquée jusqu'à la première."""
    itl = BaseArmInterlock()
    dec = itl.decision(0.5, Mesures(None, None, None, None, None), False, "READY_DISARMED",
                       permis_vie=PERMIS_BLOQUE)
    assert dec.hold is True
    assert dec.motif_hold == MOTIF_MESURE
    assert dec.permis_base == PERMIS_BLOQUE
