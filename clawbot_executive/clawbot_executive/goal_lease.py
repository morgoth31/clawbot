"""Bail de goal — référence pure, raccordée au serveur de skills (DEC-LAB-14).

Un seul goal en vol. Un timeout n'est pas une preuve d'achèvement. Un acquittement
d'annulation n'est pas un statut terminal. La réconciliation d'une exécution
inconnue est une procédure externe (geste opérateur authentifié).

Le bail ne publie aucune consigne et ne connaît ni ROS ni les actionneurs : il
n'autorise la libération du verrou d'exécution qu'après un statut terminal exact.

Persistance : un bail tenu ne doit pas disparaître avec le processus. Le journal est
écrit à chaque transition (fichier temporaire puis `os.replace` : jamais de fichier à
moitié écrit). Au démarrage, tout état non `IDLE` est relu comme `UNCERTAIN` — le goal
de l'exécution précédente n'existe plus, son issue est inconnue, et un redémarrage ne
prouve ni arrêt ni absence de mouvement. Aucun fichier ne rend le bail : seul
`force_idle()` le fait, et le serveur ne l'expose que derrière un jeton opérateur.
"""
from dataclasses import dataclass
from enum import Enum
import json
import os
from pathlib import Path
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
    reprise: bool = False          # état relu d'un processus précédent


class GoalLease:
    def __init__(self, *, max_goals: int = 10000, chemin: str | Path | None = None):
        if type(max_goals) is not int or max_goals < 1:
            raise ValueError("budget de session strictement positif requis")
        self._seen = set()
        self._max_goals = max_goals
        self._phase = Phase.IDLE
        self._goal = None
        self._last = None
        self._accepted = False
        self._reprise = False
        self._journal = Path(chemin) if chemin else None
        self._lock = threading.Lock()
        if self._journal is not None:
            self._recharger()

    # ── journal ──────────────────────────────────────────────────────────────
    def _recharger(self) -> None:
        """Relit l'état précédent. Tout état non IDLE devient UNCERTAIN (fail-closed)."""
        try:
            document = json.loads(self._journal.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            # Journal illisible : on ne sait pas ce qui s'exécutait. Le bail est tenu.
            self._phase = Phase.UNCERTAIN
            self._goal = "journal-illisible"
            self._reprise = True
            return
        if not isinstance(document, dict):
            self._phase = Phase.UNCERTAIN
            self._goal = "journal-invalide"
            self._reprise = True
            return
        phase = str(document.get("phase", ""))
        if phase not in {p.value for p in Phase}:
            self._phase = Phase.UNCERTAIN
            self._goal = "journal-invalide"
            self._reprise = True
            return
        if phase == Phase.IDLE.value:
            return
        # Une exécution était engagée : ni terminée, ni révoquée de façon prouvée.
        self._phase = Phase.UNCERTAIN
        self._goal = str(document.get("goal_id") or "reprise")
        self._reprise = True

    def _ecrire(self) -> None:
        if self._journal is None:
            return
        document = {"schema": "clawbot.goal_lease/1", "phase": self._phase.value,
                    "goal_id": self._goal, "last_terminal": self._last}
        temporaire = self._journal.with_suffix(self._journal.suffix + ".tmp")
        try:
            self._journal.parent.mkdir(parents=True, exist_ok=True)
            with open(temporaire, "w", encoding="utf-8") as flux:
                json.dump(document, flux, ensure_ascii=False)
                flux.flush()
                os.fsync(flux.fileno())
            os.replace(temporaire, self._journal)
        except OSError:
            # Journal indisponible : le bail reste tenu en mémoire, et un redémarrage
            # relira au pire un état plus prudent, jamais plus permissif.
            try:
                temporaire.unlink()
            except OSError:
                pass

    # ── lecture ───────────────────────────────────────────────────────────────
    def snapshot(self) -> Snapshot:
        with self._lock:
            return Snapshot(self._phase, self._goal, self._last, self._reprise)

    # ── transitions ───────────────────────────────────────────────────────────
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
            self._reprise = False
            self._ecrire()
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
            self._ecrire()
            return True

    def timeout(self, goal_id: str) -> bool:
        """L'appelant doit demander l'annulation et obtenir le résultat terminal exact."""
        with self._lock:
            if self._goal != goal_id or self._phase == Phase.IDLE:
                return False
            self._phase = Phase.CANCEL_PENDING
            self._ecrire()
            return True

    def cancellation_ack(self, goal_id: str, *, accepted: bool) -> bool:
        with self._lock:
            if self._goal != goal_id or self._phase not in (Phase.CANCEL_PENDING, Phase.UNCERTAIN):
                return False
            if not isinstance(accepted, bool):
                return False
            self._phase = Phase.CANCEL_PENDING if accepted else Phase.UNCERTAIN
            self._ecrire()
            return True

    def transport_lost(self, goal_id: str) -> bool:
        with self._lock:
            if self._goal != goal_id or self._phase == Phase.IDLE:
                return False
            self._phase = Phase.UNCERTAIN
            self._ecrire()
            return True

    def reconcile(self, goal_id: str, *, evidence: str = "") -> bool:
        """Disabled pending a qualified, authenticated reconciliation contract.

        A nonempty string, pathname or digest does not demonstrate revocation,
        termination or absence of motion. Only a terminal status, or the
        authenticated `force_idle()` operator gesture, releases the hold.
        """
        return False

    def force_idle(self, *, raison: str = "") -> bool:
        """Geste opérateur : rend le bail sans consulter aucune preuve de mouvement.

        Le serveur ne l'expose que derrière un jeton comparé en temps constant, et
        jamais pendant qu'une exécution est engagée. Le journal repasse à IDLE : le
        prochain démarrage ne relira pas un bail fantôme.
        """
        with self._lock:
            if self._phase == Phase.IDLE:
                return False
            self._goal = None
            self._phase = Phase.IDLE
            self._last = None
            self._accepted = False
            self._reprise = False
            self._ecrire()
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
                self._ecrire()
                return False
            self._last = ros_status
            self._goal = None
            self._phase = Phase.IDLE
            self._reprise = False
            self._ecrire()
            return True
