"""Multiplexeur à priorités de l'arbitre (P04, REQ-SAFETY-010/011/015)."""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clawbot_safety import arbitrator  # noqa: E402
from soutien_arbitre import armer, capteurs_sains, contexte, fermer, twist  # noqa: E402

ENTREES = {"teleop": 100, "nav": 50, "skill": 40, "legacy": 10}
ORDRE = sorted(ENTREES, key=ENTREES.get)       # priorité croissante
PAIRES = list(itertools.combinations(ORDRE, 2))  # (basse, haute)


@pytest.fixture
def arbitre():
    ctx = contexte()
    node = arbitrator.Arbitrator(context=ctx)
    node._now = lambda: 1000.0          # horloge simulée dès la construction
    node._horloge = lambda: 1000.0      # horloge lue par l'autorité (_now_mono)
    armer(node)                         # démarrage inhibé : armement explicite
    yield node
    fermer(node, ctx)


def tick_a(arb, t):
    """Alimente les capteurs puis exécute un tick à l'instant t."""
    capteurs_sains(arb, t)
    arb.tick()
    return arb.derniere_sortie


@pytest.mark.req("REQ-SAFETY-010")
@pytest.mark.parametrize("basse,haute", PAIRES, ids=[f"{b}<{h}" for b, h in PAIRES])
def test_priorite_entre_entrees(arbitre, basse, haute):
    """Entre deux entrées fraîches, la priorité la plus haute commande."""
    t = 1000.0
    arbitre._on_input(basse, twist(0.05))
    arbitre._on_input(haute, twist(0.30))
    sortie = tick_a(arbitre, t)

    assert sortie == (0.30, 0.0, 0.0), f"{haute} (priorité {ENTREES[haute]}) doit gagner"
    assert arbitre.etat["source"] == haute


@pytest.mark.req("REQ-SAFETY-010")
def test_entree_plus_prioritaire_gagne_apres_une_autre(arbitre):
    """L'ordre d'arrivée ne compte pas : teleop l'emporte même s'il arrive après skill."""
    t = 1000.0
    arbitre._on_input("skill", twist(0.30))
    tick_a(arbitre, t)
    assert arbitre.etat["source"] == "skill"

    arbitre._on_input("teleop", twist(0.05))
    sortie = tick_a(arbitre, t + 0.05)
    assert sortie == (0.05, 0.0, 0.0)
    assert arbitre.etat["source"] == "teleop"


@pytest.mark.req("REQ-SAFETY-011")
def test_entree_expiree_ne_rend_pas_la_main_a_la_mission(arbitre):
    """DEC-LAB-08 : la perte de l'entrée prioritaire suspend la mission.

    Comportement décidé le 2026-12-29 : quand la téléop se tait et que son
    homme-mort expire, l'autorité passe en arrêt protecteur (SAFE_IDLE, non
    verrouillé) et **ne rend pas la main** à l'entrée de priorité inférieure.
    Une reprise exige une demande explicite (`resume_mission`) ou une reprise en
    main par la téléop avec homme-mort frais. L'ancienne attente — « nav prend le
    relais » — a été écartée par décision : elle rouvrait un mouvement autonome
    sans opérateur.
    """
    t = 1000.0
    arbitre._on_input("teleop", twist(0.05))
    arbitre._on_input("nav", twist(0.30))
    tick_a(arbitre, t)
    assert arbitre.etat["source"] == "teleop"

    # teleop se tait ; nav continue d'émettre
    for i in range(1, 20):
        arbitre._on_input("nav", twist(0.30))
        sortie = tick_a(arbitre, t + 0.05 * i)

    assert sortie == (0.0, 0.0, 0.0), "aucune reprise automatique de la mission"
    assert arbitre.authority.resume_required is True
    assert arbitre.authority.global_state.value == "SAFE_IDLE"
    # arrêt protecteur, pas arrêt d'urgence verrouillé
    assert arbitre.etat["estop_latched"] is False


@pytest.mark.req("REQ-SAFETY-011")
def test_aucune_entree_valide_sortie_nulle(arbitre):
    """Sans aucune entrée fraîche, la sortie est nulle et la source inconnue."""
    sortie = tick_a(arbitre, 1000.0)
    assert sortie == (0.0, 0.0, 0.0)
    assert arbitre.etat["source"] is None


@pytest.mark.req("REQ-SAFETY-015")
def test_etat_contient_les_champs_anciens_et_nouveaux(arbitre):
    """Le champ d'état garde son sens ; les trois champs nouveaux sont présents."""
    t = 1000.0
    arbitre._on_input("teleop", twist(0.05))
    tick_a(arbitre, t)

    charge = arbitre.etat          # la charge exacte publiée sur /safety/state
    # Depuis la refonte, `state` porte l'état de l'autorité (GlobalState) et non plus
    # le verdict de garde-fou : c'est `reason` qui vaut OK / HOLD / STOP. Le sens
    # d'origine est conservé — un tick nominal ne signale aucune retenue.
    assert charge["state"] == "ARMED_AUTONOMOUS"
    assert charge["reason"] == "OK"
    assert charge["source"] == "teleop"
    assert charge["estop_latched"] is False
    assert isinstance(charge["max_callback_ms"], float)
    assert charge["max_callback_ms"] >= 0.0