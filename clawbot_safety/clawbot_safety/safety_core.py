"""Noyau d'autorité de sûreté S1 — logique pure sans dépendance rclpy.

Traçabilité : S1-01, S1-02, S1-05, S1-08, INV-03, INV-04, INV-05, INV-07, BDD-01.
Utilise exclusivement une horloge monotone injectée (`now_mono`).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Dict, Optional, Tuple

from .thresholds import STALE_S, is_stale, obstacle_stop, tilt_state

CMD_ZERO: Tuple[float, float, float] = (0.0, 0.0, 0.0)
FORBIDDEN_RESET_REQUESTERS = frozenset({"", "hermes", "s2", "mcp", "voice", "teleop", "llm"})
VOLTAGE_MIN_V = 10.5  # Seuil protecteur minimal provisoire (à qualifier ENE-01)


class GlobalState(str, Enum):
    BOOT_INHIBITED = "BOOT_INHIBITED"
    SELF_TEST = "SELF_TEST"
    SAFE_IDLE = "SAFE_IDLE"
    READY_DISARMED = "READY_DISARMED"
    ARMED_MANUAL = "ARMED_MANUAL"
    ARMED_AUTONOMOUS = "ARMED_AUTONOMOUS"
    STOPPING = "STOPPING"
    FAULT_LATCHED = "FAULT_LATCHED"
    MAINTENANCE = "MAINTENANCE"


class StopKind(str, Enum):
    OP_STOP = "OP_STOP"
    MISSION_CANCEL = "MISSION_CANCEL"
    SAFETY_LOCK = "SAFETY_LOCK"
    S0_ESTOP = "S0_ESTOP"


@dataclass(frozen=True)
class CommandDecision:
    state: GlobalState
    cmd: Tuple[float, float, float]
    source: Optional[str]
    estop_latched: bool
    reason: str


@dataclass(frozen=True)
class AuthorityReply:
    accepted: bool
    reason: str


class SafetyAuthority:
    """Autorité unique de verrouillage et d'arbitrage des commandes base (S1)."""

    PRIORITIES = {"teleop": 100, "nav": 50, "skill": 40}

    def __init__(self, cmd_timeout_s: float = 0.5, stale_s: float = STALE_S) -> None:
        self.cmd_timeout_s = float(cmd_timeout_s)
        self.stale_s = float(stale_s)
        self.global_state: GlobalState = GlobalState.BOOT_INHIBITED
        self.estop_latched: bool = False
        self.latch_reason: str = ""
        self._inputs: Dict[str, dict] = {}
        self._teleop_active: bool = False

    def complete_pbit(self, passed: bool, reason: str = "") -> AuthorityReply:
        if self.estop_latched:
            return AuthorityReply(False, f"verrou actif ({self.latch_reason})")
        if not passed:
            self.estop_latched = True
            self.latch_reason = reason or "pbit_echec"
            self.global_state = GlobalState.FAULT_LATCHED
            return AuthorityReply(False, self.latch_reason)
        self.global_state = GlobalState.READY_DISARMED
        self._inputs.clear()
        return AuthorityReply(True, "READY_DISARMED")

    def arm_operator(self, requester: str, mode: str) -> AuthorityReply:
        req = (requester or "").strip().lower()
        if req in FORBIDDEN_RESET_REQUESTERS:
            return AuthorityReply(False, f"demandeur non autorise pour armement: {requester!r}")
        if self.estop_latched or self.global_state in (
            GlobalState.BOOT_INHIBITED,
            GlobalState.FAULT_LATCHED,
            GlobalState.MAINTENANCE,
        ):
            return AuthorityReply(False, f"armement refuse en etat {self.global_state.value}")
        if mode == "manual":
            self.global_state = GlobalState.ARMED_MANUAL
        elif mode == "autonomous":
            self.global_state = GlobalState.ARMED_AUTONOMOUS
        else:
            return AuthorityReply(False, f"mode inconnu: {mode!r}")
        self._inputs.clear()
        self._teleop_active = False
        return AuthorityReply(True, self.global_state.value)

    def request_stop(self, kind: StopKind, source: str, reason: str = "") -> AuthorityReply:
        self._inputs.clear()
        self._teleop_active = False
        if kind in (StopKind.SAFETY_LOCK, StopKind.S0_ESTOP):
            self.estop_latched = True
            self.latch_reason = f"{kind.value}:{source}:{reason or 'unspecified'}"
            self.global_state = GlobalState.FAULT_LATCHED
            return AuthorityReply(True, self.latch_reason)
        if kind in (StopKind.OP_STOP, StopKind.MISSION_CANCEL):
            if not self.estop_latched and self.global_state != GlobalState.BOOT_INHIBITED:
                self.global_state = GlobalState.SAFE_IDLE
            return AuthorityReply(True, f"{kind.value}:{source}")
        return AuthorityReply(False, f"type d'arret inconnu: {kind!r}")

    def reset_estop(self, requester: str, hardware_clear: bool, sensors_healthy: bool) -> AuthorityReply:
        req = (requester or "").strip().lower()
        if req in FORBIDDEN_RESET_REQUESTERS:
            return AuthorityReply(False, f"rearmement interdit depuis {requester!r}")
        if not self.estop_latched:
            return AuthorityReply(False, "aucun verrou actif")
        if not hardware_clear:
            return AuthorityReply(False, "arret materiel S0 encore actif")
        if not sensors_healthy:
            return AuthorityReply(False, "capteurs non sains : rearmement refuse")
        self.estop_latched = False
        self.latch_reason = ""
        self._inputs.clear()
        self._teleop_active = False
        self.global_state = GlobalState.READY_DISARMED
        return AuthorityReply(True, "READY_DISARMED")

    def submit_input(
        self,
        source: str,
        cmd: Tuple[float, float, float],
        now_mono: float,
        deadman: bool = False,
    ) -> None:
        if source not in self.PRIORITIES:
            return
        if source == "teleop" and not deadman:
            # Relâchement homme-mort : arrêt immédiat et suspension sans reprise auto de la mission
            if self._teleop_active or self.global_state in (
                GlobalState.ARMED_MANUAL,
                GlobalState.ARMED_AUTONOMOUS,
            ):
                self._inputs.clear()
                self._teleop_active = False
                if not self.estop_latched and self.global_state != GlobalState.BOOT_INHIBITED:
                    self.global_state = GlobalState.SAFE_IDLE
            return
        if source == "teleop" and deadman:
            self._teleop_active = True
        self._inputs[source] = {
            "cmd": tuple(float(v) for v in cmd),
            "stamp": float(now_mono),
            "deadman": bool(deadman),
        }

    def _select_source(self, now_mono: float) -> Tuple[Optional[str], Tuple[float, float, float]]:
        best_src: Optional[str] = None
        best_prio = -1
        for src, data in list(self._inputs.items()):
            age = now_mono - data["stamp"]
            if age < 0.0 or age > self.cmd_timeout_s:
                continue
            if src == "teleop" and not data.get("deadman", False):
                continue
            if self.global_state == GlobalState.ARMED_MANUAL and src != "teleop":
                continue
            prio = self.PRIORITIES[src]
            if prio > best_prio:
                best_prio = prio
                best_src = src
        if best_src is None:
            return None, CMD_ZERO
        return best_src, self._inputs[best_src]["cmd"]

    def step(
        self,
        now_mono: float,
        front_m: float,
        roll: float,
        pitch: float,
        servo2: float,
        voltage_v: float,
        age_scan_s: float,
        age_imu_s: float,
        age_voltage_s: float,
        arm_at_rest: bool,
    ) -> CommandDecision:
        if self.estop_latched or self.global_state == GlobalState.FAULT_LATCHED:
            return CommandDecision(
                GlobalState.FAULT_LATCHED, CMD_ZERO, None, True, f"FAULT_LATCHED:{self.latch_reason}"
            )
        if self.global_state not in (GlobalState.ARMED_MANUAL, GlobalState.ARMED_AUTONOMOUS):
            return CommandDecision(
                self.global_state, CMD_ZERO, None, False, self.global_state.value
            )

        src, cmd = self._select_source(now_mono)
        if any(not math.isfinite(v) for v in cmd):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "NON_FINITE_CMD")

        moving = any(abs(v) > 1e-6 for v in cmd)
        if (
            is_stale(age_scan_s, self.stale_s)
            or is_stale(age_imu_s, self.stale_s)
            or is_stale(age_voltage_s, self.stale_s)
        ):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "SENSOR_STALE")
        if not math.isfinite(voltage_v) or voltage_v < VOLTAGE_MIN_V:
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "BATTERY_LOW")
        if not arm_at_rest and moving:
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "ARM_NOT_AT_REST")
        if obstacle_stop(front_m, moving):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "OBSTACLE_STOP")
        t_state = tilt_state(roll, pitch, servo2)
        if t_state != "ok":
            return CommandDecision(self.global_state, CMD_ZERO, None, False, t_state.upper())
        return CommandDecision(self.global_state, cmd, src, False, "OK")
