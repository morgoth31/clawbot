"""Arbitre S1 — le noyau peut lâcher, la consigne nulle ne doit pas lâcher avec lui.

Revue externe 003, constat 1 : `_appeler_autorite` rendait bien une décision nulle, mais
`_verrouiller` ne **publiait** rien depuis les callbacks (seul le tick suivant publiait, et
seulement si le noyau répondait encore). Ces cas construisent un vrai `Arbitrator` — avec
un contexte rclpy privé — et vérifient trois propriétés :

  V1  une exception du noyau pendant le tick publie immédiatement zéro et `hold=True` ;
  V2  même si `request_stop` lève à son tour, la consigne reste nulle (verrou local) ;
  V3  une fois le verrou local posé, le tick ne consulte plus le noyau du tout.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clawbot_safety import arbitrator  # noqa: E402
from clawbot_safety.safety_core import GlobalState  # noqa: E402
from soutien_arbitre import capteurs_sains, contexte, fermer  # noqa: E402

pytestmark = [pytest.mark.req("REQ-SAFETY-001")]

KWARGS = dict(now_mono=1000.0, front_m=1.0, roll=0.0, pitch=0.0, servo2=90.0,
              voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05, age_voltage_s=0.05,
              arm_at_rest=True)


class _Espion:
    def __init__(self):
        self.messages = []

    def publish(self, message):
        self.messages.append(message)


def _noeud():
    ctx = contexte()
    node = arbitrator.Arbitrator(context=ctx)
    node._now = lambda: 1000.0
    node._horloge = lambda: 1000.0
    node.pub_safe = _Espion()
    node.pub_hold = _Espion()
    return node, ctx


def _dernier_zero(espion) -> bool:
    if not espion.messages:
        return False
    m = espion.messages[-1]
    return (m.linear.x, m.linear.y, m.angular.z) == (0.0, 0.0, 0.0)


def test_v1_exception_du_noyau_publie_zero_immediatement():
    node, ctx = _noeud()
    try:
        def boom(**_kwargs):
            raise RuntimeError("invariant de suspension viole")
        node.authority.step = boom

        dec = node._appeler_autorite(**KWARGS)

        assert dec.cmd == (0.0, 0.0, 0.0)
        assert dec.state == GlobalState.FAULT_LATCHED
        assert _dernier_zero(node.pub_safe), "zéro doit être publié sans attendre le tick"
        assert node.pub_hold.messages and node.pub_hold.messages[-1].data is True
        assert node._verrou_local, "le verrou local doit être posé"
    finally:
        fermer(node, ctx)


def test_v2_consigne_nulle_meme_si_le_verrouillage_du_noyau_echoue():
    node, ctx = _noeud()
    try:
        def boom(**_kwargs):
            raise ValueError("capteur incoherent")

        def stop_casse(*_args, **_kwargs):
            raise RuntimeError("noyau inutilisable")

        node.authority.step = boom
        node.authority.request_stop = stop_casse

        dec = node._appeler_autorite(**KWARGS)

        assert dec.cmd == (0.0, 0.0, 0.0)
        assert _dernier_zero(node.pub_safe)
        assert node._verrou_local, "le verrou local doit être posé même si request_stop échoue"

        # Le verrou tient au tick suivant, alors que `request_stop` a échoué et que
        # `estop_latched` n'a pas été posé : un `step` qui rendrait une vitesse ne doit
        # pas être consulté (revue différentielle 004, constat 5).
        vus = []
        node.authority.step = lambda **kwargs: vus.append(1) or dec
        capteurs_sains(node, 1000.0)
        node.pub_safe.messages.clear()
        node.tick()
        assert vus == [], "noyau consulté malgré le verrou local"
        assert _dernier_zero(node.pub_safe)
    finally:
        fermer(node, ctx)


def test_v3_tick_ne_consulte_plus_le_noyau_apres_verrou_local():
    node, ctx = _noeud()
    try:
        appels = []

        def boom(**_kwargs):
            raise RuntimeError("invariant")

        node.authority.step = boom
        node._appeler_autorite(**KWARGS)

        node.authority.step = lambda **kwargs: appels.append(1)
        capteurs_sains(node, 1000.0)
        # Sans ces deux préparations, les assertions porteraient sur des valeurs déjà
        # présentes avant le tick : le test passerait pour une mauvaise raison
        # (revue différentielle 004, constat 5).
        node.pub_safe.messages.clear()
        node.derniere_sortie = (0.25, 0.0, 0.0)
        node.tick()

        assert appels == [], "un noyau douteux ne doit plus être consulté"
        assert node.derniere_sortie == (0.0, 0.0, 0.0)
        assert node.etat["state"] == GlobalState.FAULT_LATCHED.value
        assert node.etat["resume_required"] is True, "l'état ne doit pas relire le noyau"
        assert node.etat["protective_stop"].startswith("VERROU_LOCAL")
        assert len(node.pub_safe.messages) == 1, "un seul tick, une seule consigne"
        assert _dernier_zero(node.pub_safe)
    finally:
        fermer(node, ctx)


def test_v4_callback_deadman_en_exception_publie_zero_et_ne_tue_pas_la_boucle():
    node, ctx = _noeud()
    try:
        from std_msgs.msg import Bool

        def boom(*_args, **_kwargs):
            raise RuntimeError("invariant")

        node.authority.update_deadman = boom
        node._on_deadman(Bool(data=False))          # ne doit pas lever

        assert node._verrou_local.startswith("callback_deadman")
        assert _dernier_zero(node.pub_safe)
    finally:
        fermer(node, ctx)


def test_v5_callback_input_en_exception_publie_zero_et_verrouille():
    node, ctx = _noeud()
    try:
        from geometry_msgs.msg import Twist

        def boom(*_args, **_kwargs):
            raise RuntimeError("invariant")

        node.authority.submit_input = boom
        node._on_input("skill", Twist())            # ne doit pas lever

        assert node._verrou_local.startswith("callback_input"), node._verrou_local
        assert _dernier_zero(node.pub_safe)
    finally:
        fermer(node, ctx)


def test_v6_callback_estop_en_exception_publie_zero_et_verrouille():
    node, ctx = _noeud()
    try:
        from std_msgs.msg import Bool

        def boom(*_args, **_kwargs):
            raise RuntimeError("noyau parti")

        node.authority.request_stop = boom
        node._on_estop(Bool(data=True))              # ne doit pas lever

        assert node._verrou_local.startswith("callback_estop"), node._verrou_local
        assert _dernier_zero(node.pub_safe)
    finally:
        fermer(node, ctx)


def test_v7_service_en_exception_repond_echec_et_verrouille():
    """`@_garde_service` : un service qui lève ne tue pas la boucle et échoue explicitement."""
    node, ctx = _noeud()
    try:
        from std_srvs.srv import Trigger

        def boom(*_args, **_kwargs):
            raise RuntimeError("invariant de suspension viole")

        node.authority.arm_operator = boom
        reponse = node._sur_arm_manual(Trigger.Request(), Trigger.Response())

        assert reponse.success is False, "un défaut interne doit être un échec explicite"
        assert "defaut interne" in reponse.message, reponse.message
        assert node._verrou_local.startswith("service:_sur_arm_manual"), node._verrou_local
        assert _dernier_zero(node.pub_safe)
    finally:
        fermer(node, ctx)


def test_v8_aucun_service_ne_mute_le_noyau_sous_verrou_local():
    """Sous verrou local, un service refuse sans appeler le noyau et sans le réarmer."""
    node, ctx = _noeud()
    try:
        from std_srvs.srv import Trigger

        node._verrouiller("defaut_test")
        appels = []
        node.authority.arm_operator = lambda *a, **k: appels.append("arm")
        node.authority.reset_estop = lambda *a, **k: appels.append("reset")

        for methode in (node._sur_arm_manual, node._sur_arm_autonomous,
                        node._sur_reset_estop, node._sur_resume_mission):
            reponse = methode(Trigger.Request(), Trigger.Response())
            assert reponse.success is False, f"{methode.__name__} a repondu succes sous verrou"
            assert "verrou local" in reponse.message, reponse.message
        assert appels == [], "le noyau a été muté alors qu'il est réputé non fiable"

        # Le motif initial n'est pas réécrit par un défaut en cascade.
        node._verrouiller("defaut_suivant")
        assert node._verrou_local == "defaut_test", node._verrou_local
    finally:
        fermer(node, ctx)
