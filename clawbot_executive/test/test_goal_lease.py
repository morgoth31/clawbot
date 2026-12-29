"""Bail de goal : concurrence, orphelins, annulation, expiration, révocation.

DEC-LAB-14 : l'annulation, le timeout et la perte de client conduisent à un
comportement déterministe. Un timeout ne libère pas ; un acquittement d'annulation
n'est pas terminal ; une exécution incertaine interdit tout goal suivant.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest

from clawbot_executive.goal_lease import GoalLease, Phase


def actif() -> GoalLease:
    g = GoalLease()
    assert g.reserve('g')
    assert g.response('g', accepted=True)
    return g


def test_timeout_ne_libere_pas():
    g = actif()
    assert g.timeout('g')
    assert g.snapshot().phase == Phase.CANCEL_PENDING
    assert not g.reserve('h')


def test_acquittement_annulation_nest_pas_terminal():
    g = actif()
    g.timeout('g')
    assert g.cancellation_ack('g', accepted=True)
    assert not g.reserve('h')
    assert g.terminal('g', ros_status=5)
    assert g.reserve('h')


def test_annulation_refusee_reste_incertaine():
    g = actif()
    g.timeout('g')
    g.cancellation_ack('g', accepted=False)
    assert g.snapshot().phase == Phase.UNCERTAIN
    assert not g.reserve('h')
    assert g.terminal('g', ros_status=6)
    assert g.reserve('h')


def test_perte_de_transport_verrouille():
    g = actif()
    assert g.transport_lost('g')
    assert not g.reserve('h')
    # La révocation n'autorise rien : seule une terminaison exacte rend le bail.
    assert g.terminal('g', ros_status=5)
    assert g.reserve('h')


def test_refus_explicite_rend_le_bail():
    g = GoalLease()
    g.reserve('g')
    assert g.response('g', accepted=False)
    assert g.reserve('h')


def test_acceptation_tardive_reste_en_annulation():
    g = GoalLease()
    g.reserve('g')
    g.timeout('g')
    assert g.response('g', accepted=True)
    assert g.snapshot().phase == Phase.CANCEL_PENDING
    assert not g.reserve('h')


def test_reponse_dupliquee_ne_libere_pas():
    g = actif()
    g.timeout('g')
    assert not g.response('g', accepted=False)
    assert not g.reserve('h')


@pytest.mark.parametrize('statut', [0, 1, 2, 3, 7, None, True, '5'])
def test_statut_non_terminal(statut):
    g = actif()
    assert not g.terminal('g', ros_status=statut)
    assert not g.reserve('h')


def test_ancien_goal_ne_libere_pas_le_nouveau():
    g = actif()
    assert g.terminal('g', ros_status=6)
    assert g.reserve('h')
    assert not g.terminal('g', ros_status=5)
    assert g.snapshot().goal_id == 'h'


def test_identifiant_non_reutilisable():
    g = actif()
    g.terminal('g', ros_status=4)
    assert not g.reserve('g')


def test_reservations_concurrentes():
    g = GoalLease()
    with ThreadPoolExecutor(max_workers=8) as pool:
        resultats = list(pool.map(lambda i: g.reserve(str(i)), range(12)))
    assert sum(resultats) == 1


def test_budget_de_session():
    g = GoalLease(max_goals=1)
    assert g.reserve('g')
    g.response('g', accepted=False)
    assert not g.reserve('h')


def test_identifiant_vide_refuse():
    g = GoalLease()
    assert not g.reserve('')
    assert not g.reserve(None)
