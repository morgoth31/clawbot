"""Raccordement du bail au serveur de skills : ordre de libération du verrou.

Ces cas n'ont pas besoin de rclpy vivant : ils construisent une coquille de
`ServeurSkills` (sans `Node.__init__`) et vérifient les seuls contrats DEC-LAB-14 :
identité du goal, libération après statut terminal, blocage sur exécution incertaine.
"""
import threading

import pytest

from clawbot_executive.goal_lease import GoalLease, Phase
from clawbot_executive.serveur import ServeurSkills


class _GoalId:
    def __init__(self, valeur: bytes):
        self.uuid = valeur


class _Requete:
    mission_id = 'm1'


class _Handle:
    def __init__(self, uuid=None, statut=None):
        self.goal_id = _GoalId(uuid) if uuid is not None else None
        self.request = _Requete()
        self.is_cancel_requested = False
        self.status = statut            # status réel observé par _rendre_bail (L19)


class _Journal:
    def __init__(self):
        self.erreurs = []

    def error(self, message):
        self.erreurs.append(message)

    def warn(self, message):
        self.erreurs.append(message)


def coquille():
    serveur = object.__new__(ServeurSkills)
    serveur._bail = GoalLease()
    serveur._verrou = threading.Lock()
    serveur._preemption = threading.Event()
    serveur._en_cours = None
    serveur.skill_courant = None
    serveur.get_logger = lambda: _Journal()
    return serveur


def test_cle_goal_uuid_puis_repli():
    h = _Handle(b'\xaa\xbb')
    assert ServeurSkills._cle_goal(h) == 'aabb'
    cle = ServeurSkills._cle_goal(_Handle())
    assert cle.startswith('m1:') and len(cle) > 3


def test_cle_goal_uuid_rclpy_en_tableau():
    """rclpy expose goal_id.uuid en array.array('B') : véracité ambiguë, à convertir."""
    import array

    h = _Handle(array.array('B', [1, 2, 3]))
    assert ServeurSkills._cle_goal(h) == '010203'


def test_liberation_apres_statut_terminal():
    s = coquille()
    h = _Handle(b'\x01\x02', statut=4)      # STATUS_SUCCEEDED observé
    cle = ServeurSkills._cle_goal(h)
    assert s._bail.reserve(cle)
    assert s._bail.response(cle, accepted=True)
    s._en_cours = h
    s.skill_courant = 'move_relative'
    s._preemption.set()

    s._rendre_bail(h, cle, 4)

    assert s._bail.snapshot().phase == Phase.IDLE
    assert s._bail.snapshot().last_terminal == 4
    assert s._en_cours is None and s.skill_courant is None
    assert not s._preemption.is_set()


def test_annulation_exige_acquittement_puis_statut():
    s = coquille()
    h = _Handle(b'\x03', statut=5)          # STATUS_CANCELED observé
    cle = ServeurSkills._cle_goal(h)
    s._bail.reserve(cle)
    s._bail.response(cle, accepted=True)
    s._en_cours = h

    s._rendre_bail(h, cle, 5)

    assert s._bail.snapshot().phase == Phase.IDLE
    assert s._bail.snapshot().last_terminal == 5
    assert s._en_cours is None


def test_statut_absent_ne_libere_pas():
    """Sans statut observable, la libération est refusée : le bail reste tenu."""
    s = coquille()
    h = _Handle(b'\x0a', statut=None)
    cle = ServeurSkills._cle_goal(h)
    s._bail.reserve(cle)
    s._bail.response(cle, accepted=True)
    s._en_cours = h

    s._rendre_bail(h, cle, 4)

    assert s._bail.snapshot().phase != Phase.IDLE
    assert s._en_cours is h
    assert not s._bail.reserve('autre')


def test_statut_incoherent_ne_libere_pas():
    s = coquille()
    h = _Handle(b'\x0b', statut=2)          # STATUS_EXECUTING alors qu'on annonce 4
    cle = ServeurSkills._cle_goal(h)
    s._bail.reserve(cle)
    s._bail.response(cle, accepted=True)
    s._en_cours = h

    s._rendre_bail(h, cle, 4)

    assert s._en_cours is h
    assert not s._bail.reserve('autre')


def test_execution_incertaine_bloque_le_verrou():
    s = coquille()
    h = _Handle(b'\x04')
    cle = ServeurSkills._cle_goal(h)
    assert s._bail.reserve(cle)
    assert s._bail.response(cle, accepted=True)
    s._en_cours = h

    # Statut non exact : le bail passe en UNCERTAIN, le verrou reste posé.
    s._rendre_bail(h, cle, None)

    assert s._bail.snapshot().phase == Phase.UNCERTAIN
    assert s._en_cours is h
    assert not s._bail.reserve('autre')


def test_cle_inconnue_ne_rend_pas_le_bail():
    s = coquille()
    h = _Handle(b'\x08')
    s._en_cours = h

    # Clé inconnue du bail : aucun statut rendu, le verrou d'exécution reste posé.
    s._rendre_bail(h, 'cle-inconnue', 4)

    assert s._bail.snapshot().phase == Phase.IDLE
    assert s._en_cours is h


def test_goal_suivant_refuse_tant_que_non_terminal():
    s = coquille()
    h = _Handle(b'\x05')
    cle = ServeurSkills._cle_goal(h)
    s._bail.reserve(cle)
    s._bail.response(cle, accepted=True)
    s._bail.timeout(cle)
    # Annulation demandée, pas acquittée : l'orphelin interdit un nouveau bail.
    assert not s._bail.reserve('suivant')


def test_stop_ne_prend_pas_le_bail():
    """`stop` préempte le goal en cours : il ne doit pas être refusé par son bail."""
    s = coquille()
    cle_mission = ServeurSkills._cle_goal(_Handle(b'\x06'))
    s._bail.reserve(cle_mission)
    s._bail.response(cle_mission, accepted=True)
    # La clé d'un stop est None par construction dans executer_goal ; vérifier que
    # la coquille ne réserve rien quand la clé est absente.
    s._rendre_bail(_Handle(b'\x07'), None, 5)
    assert s._bail.snapshot().goal_id == cle_mission
