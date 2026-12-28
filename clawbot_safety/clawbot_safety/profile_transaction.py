"""Gestionnaire transactionnel des profils de tâche (CB-051 partie critique / CAP-01 / CAP-03 / V06).

Garanties :
  - Toute transition est transactionnelle : admission -> annulation/arrêt -> libération conflits
    -> activation -> vérification READY -> commit ; sinon rollback automatique vers `SAFE_IDLE`
    sans reprise de mission.
  - Exclusion mutuelle stricte : un seul producteur `map->odom` (`MAPPING` vs `NAVIGATION`),
    base et bras mutuellement exclusifs (`INV-07`).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Dict, FrozenSet, Tuple


class TaskProfile(str, Enum):
    SAFE_IDLE = "SAFE_IDLE"
    TELEOP = "TELEOP"
    MAPPING = "MAPPING"
    NAVIGATION = "NAVIGATION"
    SCAN_3D = "SCAN_3D"
    MANIPULATION = "MANIPULATION"
    MAINTENANCE = "MAINTENANCE"
    DREAMING = "DREAMING"


# Ressources exclusives par profil (aucun conflit concurrent toléré)
PROFILE_EXCLUSIVE_RESOURCES: Dict[TaskProfile, FrozenSet[str]] = {
    TaskProfile.SAFE_IDLE: frozenset(),
    TaskProfile.TELEOP: frozenset({"base_motion"}),
    TaskProfile.MAPPING: frozenset({"base_motion", "map_to_odom"}),
    TaskProfile.NAVIGATION: frozenset({"base_motion", "map_to_odom"}),
    TaskProfile.SCAN_3D: frozenset({"depth_camera"}),
    TaskProfile.MANIPULATION: frozenset({"arm_motion", "base_locked"}),
    TaskProfile.MAINTENANCE: frozenset({"prod_maintenance"}),
    TaskProfile.DREAMING: frozenset({"background_compute"}),
}


@dataclass(frozen=True)
class TransitionResult:
    committed: bool
    active_profile: TaskProfile
    rolled_back_to_safe: bool
    reason: str
    steps_executed: Tuple[str, ...]


class ProfileTransactionManager:
    def __init__(self) -> None:
        self.active_profile: TaskProfile = TaskProfile.SAFE_IDLE

    def transition(
        self,
        target: TaskProfile,
        safety_allows: bool,
        cancel_and_confirm_stop: Callable[[], bool],
        release_resources: Callable[[TaskProfile], bool],
        activate_target: Callable[[TaskProfile], bool],
        verify_ready: Callable[[TaskProfile], bool],
    ) -> TransitionResult:
        steps = []
        if not safety_allows and target != TaskProfile.SAFE_IDLE:
            return TransitionResult(False, self.active_profile, False, "ADMISSION_REFUSED_SAFETY", ())

        if target == self.active_profile:
            return TransitionResult(True, self.active_profile, False, "ALREADY_ACTIVE", ("noop",))

        steps.append("cancel_and_confirm_stop")
        if not cancel_and_confirm_stop():
            self.active_profile = TaskProfile.SAFE_IDLE
            return TransitionResult(False, TaskProfile.SAFE_IDLE, True, "STOP_NOT_CONFIRMED", tuple(steps))

        steps.append("release_resources")
        if not release_resources(self.active_profile):
            self.active_profile = TaskProfile.SAFE_IDLE
            return TransitionResult(False, TaskProfile.SAFE_IDLE, True, "RELEASE_FAILED", tuple(steps))

        if target == TaskProfile.SAFE_IDLE:
            self.active_profile = TaskProfile.SAFE_IDLE
            return TransitionResult(True, TaskProfile.SAFE_IDLE, False, "COMMITTED_SAFE", tuple(steps))

        steps.append("activate_target")
        if not activate_target(target):
            release_resources(target)
            self.active_profile = TaskProfile.SAFE_IDLE
            return TransitionResult(False, TaskProfile.SAFE_IDLE, True, "ACTIVATE_FAILED", tuple(steps))

        steps.append("verify_ready")
        if not verify_ready(target):
            release_resources(target)
            self.active_profile = TaskProfile.SAFE_IDLE
            return TransitionResult(False, TaskProfile.SAFE_IDLE, True, "VERIFY_READY_FAILED", tuple(steps))

        self.active_profile = target
        steps.append("committed")
        return TransitionResult(True, target, False, "COMMITTED", tuple(steps))
