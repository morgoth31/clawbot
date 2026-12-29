"""Réconciliation contrôlée d'un état UNCERTAIN (DEC-LAB-14).

Une exécution incertaine ne doit jamais être reprise implicitement : la sortie
exige une preuve opérateur, ne produit aucun statut de succès et ne rejoue rien.
"""
import threading

import pytest

from clawbot_executive.goal_lease import GoalLease, Phase
from clawbot_executive.serveur import ServeurSkills


class _Log:
    def __init__(self):
        self.lignes = []

    def warn(self, message):
        self.lignes.append(message)

    def error(self, message):
        self.lignes.append(message)


class _GoalId:
    def __init__(self, valeur: bytes):
        self.uuid = valeur


class _Requete:
    mission_id = 'm'


class _Handle:
    def __init__(self, uuid=b'\x09'):
        self.goal_id = _GoalId(uuid)
        self.request = _Requete()


def incertain() -> GoalLease:
    g = GoalLease()
    assert g.reserve('g')
    assert g.response('g', accepted=True)
    assert g.transport_lost('g')
    assert g.snapshot().phase == Phase.UNCERTAIN
    return g


def test_reconciliation_exige_une_preuve():
    g = incertain()
    assert not g.reconcile('g')
    assert g.reconcile('g', evidence='condensat')
    assert g.snapshot().phase == Phase.IDLE
    assert g.snapshot().last_terminal is None


def test_reconciliation_ne_rend_pas_lidentifiant_reutilisable():
    g = incertain()
    assert g.reconcile('g', evidence='c')
    assert not g.reserve('g')


def test_reconciliation_refusee_hors_uncertain():
    g = GoalLease()
    assert g.reserve('g')
    assert g.response('g', accepted=True)
    assert not g.reconcile('g', evidence='c')
    assert g.snapshot().phase == Phase.ACTIVE


def coquille():
    s = object.__new__(ServeurSkills)
    s._bail = GoalLease()
    s._verrou = threading.Lock()
    s._preemption = threading.Event()
    s._en_cours = None
    s.skill_courant = None
    journal = _Log()
    s.get_logger = lambda: journal
    return s, journal


def test_serveur_refuse_sans_preuve_lisible(tmp_path):
    s, _ = coquille()
    s._bail.reserve('g')
    s._bail.response('g', accepted=True)
    s._bail.transport_lost('g')
    resultat = s.reconcilier(tmp_path / 'absente.md')
    assert resultat['ok'] is False and resultat['raison'] == 'preuve absente'
    assert s._bail.snapshot().phase == Phase.UNCERTAIN


def test_serveur_reconcilie_sous_preuve_et_ne_rejoue_pas(tmp_path):
    s, journal = coquille()
    h = _Handle()
    cle = ServeurSkills._cle_goal(h)
    s._bail.reserve(cle)
    s._bail.response(cle, accepted=True)
    s._bail.transport_lost(cle)
    s._en_cours = h
    s.skill_courant = 'move_relative'
    s._preemption.set()

    preuve = tmp_path / 'constat.md'
    preuve.write_text('constat operateur : aucun processus vivant, aucune consigne\n')

    resultat = s.reconcilier(preuve)

    assert resultat['ok'] is True
    assert resultat['rejoue'] is False
    assert resultat['phase'] == 'IDLE'
    assert len(resultat['preuve_sha256']) == 64
    assert s._en_cours is None and s.skill_courant is None
    assert not s._preemption.is_set()
    assert s._bail.snapshot().phase == Phase.IDLE
    assert not s._bail.reserve(cle)          # identifiant consume : aucun rejeu
    assert journal.lignes and 'reconcilie' in journal.lignes[-1]


def test_serveur_refuse_si_aucun_etat_incertain(tmp_path):
    s, _ = coquille()
    preuve = tmp_path / 'p.md'
    preuve.write_text('x')
    assert s.reconcilier(preuve)['ok'] is False
