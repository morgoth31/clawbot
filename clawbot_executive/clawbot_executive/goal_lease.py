"""Bail de goal — référence pure, raccordée au serveur de skills (DEC-LAB-14).

Un seul goal en vol. Un timeout n'est pas une preuve d'achèvement. Un acquittement
d'annulation n'est pas un statut terminal. La réconciliation d'une exécution
inconnue est une procédure externe (redémarrage du nœud ou geste opérateur).

Le bail ne publie aucune consigne et ne connaît ni ROS ni les actionneurs : il
n'autorise la libération du verrou d'exécution qu'après un statut terminal exact.
"""
from dataclasses import dataclass
from enum import Enum
import threading


class Phase(str, Enum):
    IDLE = 'IDLE'
    SUBMITTING = 'SUBMITTING'
    ACTIVE = 'ACTIVE'
    CANCEL_PENDING = 'CANCEL_PENDING'
    UNCERTAIN = 'UNCERTAIN'


@dataclass(frozen=True)
class Snapshot:
    phase: Phase
    goal_id: str | None
    last_terminal: int | None


class GoalLease:
    def __init__(self, *, max_goals: int = 10000):
        if type(max_goals) is not int or max_goals < 1:
            raise ValueError("budget de session strictement positif requis")
        self._seen = set()
        self._max_goals = max_goals
        self._phase = Phase.IDLE
        self._goal = None
        self._last = None
        self._accepted = False
        self._lock = threading.Lock()

    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(self._phase, self._goal, self._last)

    def reserve(self, goal_id: str) -> bool:
        with self._lock:
            if (self._phase != Phase.IDLE or not isinstance(goal_id, str) or not goal_id
                    or goal_id in self._seen or len(self._seen) >= self._max_goals):
                return False
            self._seen.add(goal_id)
            self._goal = goal_id
            self._phase = Phase.SUBMITTING
            self._last = None
            self._accepted = False
            return True

    def response(self, goal_id: str, *, accepted: bool) -> bool:
        with self._lock:
            if self._goal != goal_id or self._phase not in (
                    Phase.SUBMITTING, Phase.CANCEL_PENDING, Phase.UNCERTAIN):
                return False
            if not isinstance(accepted, bool) or self._accepted:
                return False
            if accepted:
                self._accepted = True
            if not accepted:
                # Refus explicite de cette soumission précise : le bail est rendu.
                self._goal = None
                self._phase = Phase.IDLE
            elif self._phase == Phase.SUBMITTING:
                self._phase = Phase.ACTIVE
            else:
                self._phase = Phase.CANCEL_PENDING
            return True

    def timeout(self, goal_id: str) -> bool:
        """L'appelant doit demander l'annulation et obtenir le résultat terminal exact."""
        with self._lock:
            if self._goal != goal_id or self._phase == Phase.IDLE:
                return False
            self._phase = Phase.CANCEL_PENDING
            return True

    def cancellation_ack(self, goal_id: str, *, accepted: bool) -> bool:
        with self._lock:
            if self._goal != goal_id or self._phase not in (Phase.CANCEL_PENDING, Phase.UNCERTAIN):
                return False
            if not isinstance(accepted, bool):
                return False
            self._phase = Phase.CANCEL_PENDING if accepted else Phase.UNCERTAIN
            return True

    def transport_lost(self, goal_id: str) -> bool:
        with self._lock:
            if self._goal != goal_id or self._phase == Phase.IDLE:
                return False
            self._phase = Phase.UNCERTAIN
            return True

    def reconcile(self, goal_id: str, *, evidence: str = "") -> bool:
        """Sortie explicite d'UNCERTAIN, sous preuve opérateur.

        Ne produit AUCUN statut terminal et ne rejoue rien : la tâche reste
        « tentée » (identifiant non réutilisable). Sans preuve, refus.
        """
        with self._lock:
            if (self._goal != goal_id or self._phase != Phase.UNCERTAIN
                    or not isinstance(evidence, str) or not evidence):
                return False
            self._last = None
            self._goal = None
            self._phase = Phase.IDLE
            return True

    def terminal(self, goal_id: str, *, ros_status: int) -> bool:
        """4 SUCCEEDED, 5 CANCELED, 6 ABORTED ; terminaison de transport seulement.

        Le succès métier reste régi par DEC-LAB-10 et result_contract. L'action
        suivante exige aussi les contrôles S1/session, externes à cette référence.
        """
        with self._lock:
            if self._goal != goal_id or self._phase == Phase.IDLE:
                return False
            if type(ros_status) is not int or ros_status not in (4, 5, 6):
                self._phase = Phase.UNCERTAIN
                return False
            self._last = ros_status
            self._goal = None
            self._phase = Phase.IDLE
            return True
