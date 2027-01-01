"""Noyau d'autorité de sûreté S1 — logique pure sans dépendance rclpy (Revue corrective S04 / CB-040).

Traçabilité : S1-01, S1-02, S1-05, S1-06, S1-08, INV-03, INV-04, INV-05, INV-07, BDD-01.
Correctifs S04 :
  - Authentification fail-closed par jeton opérateur côté serveur (jamais simple chaîne auto-déclarée).
  - Homme-mort séparé (`update_deadman`) : jamais déduit d'une vitesse non nulle.
  - Perte téléop -> `SAFE_IDLE` + purge des commandes autonomes (aucune reprise auto de mission).
  - Protection omnidirectionnelle conservatrice : marche arrière et translation latérale inhibées
    par défaut tant que la couverture LiDAR 360° n'est pas qualifiée en T4 (`S1-06`).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hmac
import math
from typing import Dict, Optional, Tuple

from .thresholds import BATTERY_FLOOR, STALE_S, is_stale, obstacle_stop, tilt_state

CMD_ZERO: Tuple[float, float, float] = (0.0, 0.0, 0.0)
FORBIDDEN_RESET_REQUESTERS = frozenset({"", "hermes", "s2", "mcp", "voice", "teleop", "llm"})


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
    # DEC-LAB-08 : arrêt protecteur (perte d'homme-mort, garde-fou) — NON verrouillé.
    # Il suspend le mouvement et la mission sans exiger de réarmement du verrou,
    # mais la reprise reste explicite (voir `resume_mission`).
    PROTECTIVE_STOP = "PROTECTIVE_STOP"


@dataclass(frozen=True)
class CommandDecision:
    state: GlobalState
    cmd: Tuple[float, float, float]
    source: Optional[str]
    estop_latched: bool
    reason: str
    base_speed_zero: bool = True


@dataclass(frozen=True)
class AuthorityReply:
    accepted: bool
    reason: str


class SafetyAuthority:
    """Autorité unique de verrouillage et d'arbitrage des commandes base (S1)."""

    PRIORITIES = {"teleop": 100, "nav": 50, "skill": 40}

    def __init__(
        self,
        cmd_timeout_s: float = 0.5,
        stale_s: float = STALE_S,
        operator_token: Optional[str] = None,
        allow_holonomic_unqualified: bool = False,
        jeton_obligatoire: bool = False,
    ) -> None:
        self.cmd_timeout_s = float(cmd_timeout_s)
        self.stale_s = float(stale_s)
        self._operator_token: Optional[str] = operator_token
        self.allow_holonomic_unqualified = bool(allow_holonomic_unqualified)
        # P2-01 : un nœud de terrain refuse d'armer s'il n'a aucun jeton à comparer. Sans ce
        # drapeau, l'absence de jeton configuré vaut « pas d'authentification requise », ce qui
        # est un fail-open. Le banc et les tests unitaires gardent le comportement historique ;
        # le nœud `clawbot-safety-state` construit son autorité avec `jeton_obligatoire=True`.
        self.jeton_obligatoire = bool(jeton_obligatoire)

        self.global_state: GlobalState = GlobalState.BOOT_INHIBITED
        self.estop_latched: bool = False
        self.latch_reason: str = ""
        self._inputs: Dict[str, dict] = {}
        self._deadman_held: bool = False
        self._deadman_stamp: Optional[float] = None
        self._teleop_was_active: bool = False
        # DEC-LAB-08 : après un arrêt protecteur, la mission reste suspendue tant
        # qu'une reprise explicite n'a pas été accordée par S1.
        self.resume_required: bool = False
        self.protective_stop_reason: str = ""
        self._armed_before_protective: Optional[GlobalState] = None

    def _authenticate_operator(self, requester: str, auth_token: Optional[str]) -> Tuple[bool, str]:
        req = (requester or "").strip().lower()
        if req in FORBIDDEN_RESET_REQUESTERS:
            return False, f"demandeur interdit: {requester!r}"
        if self._operator_token is None and self.jeton_obligatoire:
            return False, "aucun jeton operateur configure : armement refuse"
        if self._operator_token is not None:
            if not auth_token or not hmac.compare_digest(auth_token, self._operator_token):
                return False, "jeton operateur invalide ou absent"
        return True, "ok"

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

    def arm_operator(self, requester: str, mode: str, auth_token: Optional[str] = None) -> AuthorityReply:
        ok, msg = self._authenticate_operator(requester, auth_token)
        if not ok:
            return AuthorityReply(False, f"armement refuse: {msg}")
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
        self._teleop_was_active = False
        return AuthorityReply(True, self.global_state.value)

    def disarm(self, source: str = "operator") -> AuthorityReply:
        return self.request_stop(StopKind.OP_STOP, source=source, reason="disarm")

    def request_stop(self, kind: StopKind, source: str, reason: str = "") -> AuthorityReply:
        self._inputs.clear()
        self._teleop_was_active = False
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

    def reset_estop(
        self,
        requester: str,
        hardware_clear: bool,
        sensors_healthy: bool,
        auth_token: Optional[str] = None,
    ) -> AuthorityReply:
        ok, msg = self._authenticate_operator(requester, auth_token)
        if not ok:
            return AuthorityReply(False, f"rearmement interdit: {msg}")
        if not self.estop_latched:
            return AuthorityReply(False, "aucun verrou actif")
        if not hardware_clear:
            return AuthorityReply(False, "arret materiel S0 encore actif")
        if not sensors_healthy:
            return AuthorityReply(False, "capteurs non sains : rearmement refuse")
        self.estop_latched = False
        self.latch_reason = ""
        self._inputs.clear()
        self._teleop_was_active = False
        self.global_state = GlobalState.READY_DISARMED
        return AuthorityReply(True, "READY_DISARMED")

    def resume_mission(
        self,
        requester: str,
        sensors_healthy: bool,
        auth_token: Optional[str] = None,
    ) -> AuthorityReply:
        """DEC-LAB-08 : reprise explicite après un arrêt protecteur.

        Refusée si l'authentification échoue, si aucun arrêt protecteur n'est en
        cours, si un verrou est actif, ou si S1 n'a pas validé les préconditions
        (capteurs sains). La mission ne reprend jamais d'elle-même.
        """
        ok, msg = self._authenticate_operator(requester, auth_token)
        if not ok:
            return AuthorityReply(False, f"reprise refusee: {msg}")
        if self.estop_latched or self.global_state == GlobalState.FAULT_LATCHED:
            return AuthorityReply(False, "reprise refusee: verrou actif")
        if not self.resume_required:
            return AuthorityReply(False, "aucun arret protecteur en cours")
        if not sensors_healthy:
            return AuthorityReply(False, "capteurs non sains : reprise refusee")

        self.resume_required = False
        self.protective_stop_reason = ""
        self._inputs.clear()
        self._teleop_was_active = False
        self.global_state = self._armed_before_protective or GlobalState.ARMED_AUTONOMOUS
        self._armed_before_protective = None
        return AuthorityReply(True, f"REPRISE:{self.global_state.value}")

    def update_deadman(self, held: bool, now_mono: float) -> None:
        """Met à jour l'état explicite de l'homme-mort (séparé de /cmd_vel/teleop)."""
        self._deadman_held = bool(held)
        self._deadman_stamp = float(now_mono)
        if not self._deadman_held and self._teleop_was_active:
            self._inputs.clear()
            self._teleop_was_active = False
            if not self.estop_latched and self.global_state not in (
                GlobalState.BOOT_INHIBITED,
                GlobalState.FAULT_LATCHED,
            ):
                self.global_state = GlobalState.SAFE_IDLE

    def _deadman_is_fresh_and_held(self, now_mono: float) -> bool:
        if not self._deadman_held or self._deadman_stamp is None:
            return False
        age = now_mono - self._deadman_stamp
        return 0.0 <= age <= self.cmd_timeout_s

    def submit_input(
        self,
        source: str,
        cmd: Tuple[float, float, float],
        now_mono: float,
        deadman: Optional[bool] = None,
    ) -> None:
        if source not in self.PRIORITIES:
            return
        # DEC-LAB-08 : après un arrêt protecteur, les sources de mission restent
        # ignorées jusqu'à reprise explicite. La téléop reste possible — c'est
        # l'opérateur qui reprend la main, avec un homme-mort frais.
        if self.resume_required and source != "teleop":
            return
        if source == "teleop" and deadman is not None:
            self.update_deadman(deadman, now_mono)
        if source == "teleop" and not self._deadman_is_fresh_and_held(now_mono):
            return
        # DEC-LAB-08 : ressaisir l'homme-mort est un acte explicite de l'opérateur.
        # La téléop reprend la main en manuel ; la mission, elle, reste suspendue.
        if self.resume_required and source == "teleop" and not self.estop_latched:
            self.resume_required = False
            self.protective_stop_reason = ""
            self._armed_before_protective = None
            self.global_state = GlobalState.ARMED_MANUAL
        if source == "teleop":
            self._teleop_was_active = True
        self._inputs[source] = {
            "cmd": tuple(float(v) for v in cmd),
            "stamp": float(now_mono),
        }

    def _select_source(self, now_mono: float) -> Tuple[Optional[str], Tuple[float, float, float]]:
        # Si la téléop était active et l'homme-mort expire -> arrêt protecteur sans
        # reprise automatique de la mission (DEC-LAB-08).
        if self._teleop_was_active and not self._deadman_is_fresh_and_held(now_mono):
            self._inputs.clear()
            self._teleop_was_active = False
            self.resume_required = True
            self.protective_stop_reason = f"{StopKind.PROTECTIVE_STOP.value}:DEADMAN_EXPIRED"
            if not self.estop_latched and self.global_state in (
                GlobalState.ARMED_MANUAL,
                GlobalState.ARMED_AUTONOMOUS,
            ):
                self._armed_before_protective = self.global_state
                self.global_state = GlobalState.SAFE_IDLE
            return None, CMD_ZERO

        best_src: Optional[str] = None
        best_prio = -1
        for src, data in list(self._inputs.items()):
            age = now_mono - data["stamp"]
            if age < 0.0 or age > self.cmd_timeout_s:
                continue
            if src == "teleop" and not self._deadman_is_fresh_and_held(now_mono):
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

    def permis_reflexe(self, arm_at_rest: bool, now_mono: float) -> str:
        """Permis de cycle de vie pour le réflexe SIM (pas une authentification).

        Les anciennes interdictions directionnelles restent dans step(), pas ici.
        Le transport mesuré du bras, le verrou et la suspension restent impératifs.
        """
        if self.estop_latched or self.resume_required or not arm_at_rest:
            return "blocked"
        deadman = self._deadman_is_fresh_and_held(now_mono)
        if self.global_state == GlobalState.ARMED_MANUAL:
            return "manual" if deadman else "blocked"
        if self.global_state == GlobalState.ARMED_AUTONOMOUS:
            return "autonomous_teleop" if deadman else "autonomous"
        return "blocked"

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
                GlobalState.FAULT_LATCHED, CMD_ZERO, None, True, f"FAULT_LATCHED:{self.latch_reason}", True
            )
        if self.global_state not in (GlobalState.ARMED_MANUAL, GlobalState.ARMED_AUTONOMOUS):
            return CommandDecision(
                self.global_state, CMD_ZERO, None, False, self.global_state.value, True
            )

        src, cmd = self._select_source(now_mono)
        if self.global_state not in (GlobalState.ARMED_MANUAL, GlobalState.ARMED_AUTONOMOUS):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, self.global_state.value, True)

        if any(not math.isfinite(v) for v in cmd):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "NON_FINITE_CMD", True)

        vx, vy, wz = cmd
        moving = any(abs(v) > 1e-6 for v in cmd)

        # S1-06 : mobilité omnidirectionnelle non couverte (arrière/latéral) inhibée tant que non qualifiée
        if not self.allow_holonomic_unqualified and (vx < -1e-6 or abs(vy) > 1e-6):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "HOLONOMIC_UNQUALIFIED_DIR", True)

        if (
            is_stale(age_scan_s, self.stale_s)
            or is_stale(age_imu_s, self.stale_s)
            or is_stale(age_voltage_s, self.stale_s)
        ):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "SENSOR_STALE", True)
        if not math.isfinite(voltage_v) or voltage_v < BATTERY_FLOOR:
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "BATTERY_LOW", True)
        if not arm_at_rest and moving:
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "ARM_NOT_AT_REST", True)
        if obstacle_stop(front_m, moving):
            return CommandDecision(self.global_state, CMD_ZERO, None, False, "OBSTACLE_STOP", True)
        t_state = tilt_state(roll, pitch, servo2)
        if t_state != "ok":
            return CommandDecision(self.global_state, CMD_ZERO, None, False, t_state.upper(), True)
        return CommandDecision(self.global_state, cmd, src, False, "OK", not moving)
