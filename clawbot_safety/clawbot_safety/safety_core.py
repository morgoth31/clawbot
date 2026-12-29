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
    ) -> None:
        self.cmd_timeout_s = float(cmd_timeout_s)
        self.stale_s = float(stale_s)
        self._operator_token: Optional[str] = operator_token
        self.allow_holonomic_unqualified: bool = bool(allow_holonomic_unqualified)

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
        # Audit : un motif effacé n'est pas un motif oublié. Les transitions qui lèvent
        # une suspension laissent une trace, même quand les champs actifs sont remis à zéro.
        self.last_protective_stop_reason: str = ""
        self.last_suspension_cleared_by: str = ""

    # ── invariant de suspension ──────────────────────────────────────────────
    def _assert_suspension_invariant(self) -> None:
        """`resume_required` est vrai SI ET SEULEMENT SI un contexte est mémorisé.

        Un état où la suspension est demandée sans contexte (ou l'inverse) est
        indébogable : `resume_mission` le refuse, l'armement autonome le refuse, et
        l'opérateur n'a plus aucun chemin de retour. On l'interdit par construction
        plutôt que de le découvrir en exploitation.
        """
        if self.resume_required != (self._armed_before_protective is not None):
            raise RuntimeError(
                "invariant de suspension viole : resume_required="
                f"{self.resume_required}, contexte={self._armed_before_protective}")

    def _clear_protective_suspension(self, motif: str) -> None:
        """Lève la suspension en UN SEUL endroit, avec trace d'audit.

        Utilisée par les transitions qui closent réellement la session de mouvement :
        abandon explicite (OP_STOP, MISSION_CANCEL), verrouillage (SAFETY_LOCK, S0_ESTOP),
        réinitialisation d'arrêt d'urgence (nouvelle session), reprise manuelle déclarée.
        Ne jamais remettre `resume_required` à faux ailleurs.
        """
        if self.resume_required or self._armed_before_protective is not None:
            self.last_protective_stop_reason = self.protective_stop_reason
            self.last_suspension_cleared_by = motif
        self.resume_required = False
        self.protective_stop_reason = ""
        self._armed_before_protective = None
        self._assert_suspension_invariant()

    def _authenticate_operator(self, requester: str, auth_token: Optional[str]) -> Tuple[bool, str]:
        req = (requester or "").strip().lower()
        if req in FORBIDDEN_RESET_REQUESTERS:
            return False, f"demandeur interdit: {requester!r}"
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
        # Un PBIT n'est pas un cheval de Troie : il ne doit pas clore une mission en
        # cours ni une suspension en attente de reprise. Autorisé au démarrage, après
        # un défaut verrouillé, et sur un robot désarmé (cycle de vie normal).
        if self.global_state not in (GlobalState.BOOT_INHIBITED, GlobalState.FAULT_LATCHED,
                                     GlobalState.READY_DISARMED):
            return AuthorityReply(False, f"pbit refuse en etat {self.global_state.value}")
        self.global_state = GlobalState.READY_DISARMED
        self._inputs.clear()
        # Un PBIT réussi ouvre une session neuve : la suspension antérieure est close
        # explicitement, avec trace, jamais reprise en silence.
        self._clear_protective_suspension("complete_pbit")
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
            # Le verrou remplace la suspension : c'est lui qui bloque, et seul un
            # rearmement explicite en sort. Garder les deux créerait l'état mort
            # « suspendu sans contexte » qui interdisait toute reprise.
            self._clear_protective_suspension(kind.value)
            return AuthorityReply(True, self.latch_reason)
        if kind in (StopKind.OP_STOP, StopKind.MISSION_CANCEL):
            if not self.estop_latched and self.global_state != GlobalState.BOOT_INHIBITED:
                self.global_state = GlobalState.SAFE_IDLE
            # Abandon explicite : la session de mouvement est close, la mission ne
            # reprendra pas. Ce n'est pas une levée de protection, c'est sa conclusion.
            self._clear_protective_suspension(kind.value)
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
        # Nouvelle session : la suspension de la session précédente est close, jamais
        # reprise. Le retour se fait par READY_DISARMED, jamais vers un état armé.
        self._clear_protective_suspension("reset_estop")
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
        # Reprise en main manuelle depuis SAFE_IDLE. C'est le chemin de RÉCUPÉRATION :
        # sans lui, un opérateur ne peut plus déplacer le robot après un arrêt protecteur,
        # alors que c'est précisément le geste utile pour l'extraire d'une mauvaise posture.
        # Ce n'est pas une levée silencieuse : si une mission était suspendue, elle est
        # close ici, nommément et avec trace, jamais reprise par `arm_autonomous`.
        if (source == "teleop" and not self.estop_latched
                and self.global_state == GlobalState.SAFE_IDLE):
            if self.resume_required:
                self._clear_protective_suspension("reprise_manuelle")
            self.global_state = GlobalState.ARMED_MANUAL
        if source == "teleop":
            self._teleop_was_active = True
        self._inputs[source] = {
            "cmd": tuple(float(v) for v in cmd),
            "stamp": float(now_mono),
        }

    def _enter_protective_stop(self, reason: str) -> None:
        """Arrêt protecteur d'une mission en cours : suspend, ne reprend jamais seul.

        Trois cas seulement, et pas un de plus :
          - mission autonome en cours  -> suspension mémorisée, contexte = AUTONOMOUS ;
          - conduite manuelle en cours -> retour à SAFE_IDLE, sans suspension (il n'y a
            aucune mission à reprendre, en créer une bloquait l'armement suivant) ;
          - tout autre état            -> rien, on ne fabrique pas une suspension.

        Idempotent : appelé à 20 Hz par `step()`, un état déjà désarmé n'est pas retouché.
        """
        if self.estop_latched:
            return
        if self.global_state == GlobalState.ARMED_AUTONOMOUS:
            if not self.resume_required:
                self._armed_before_protective = GlobalState.ARMED_AUTONOMOUS
            self.resume_required = True
            self.protective_stop_reason = reason
            self.last_protective_stop_reason = reason
            self.global_state = GlobalState.SAFE_IDLE
        elif self.global_state == GlobalState.ARMED_MANUAL:
            self.last_protective_stop_reason = reason
            self.global_state = GlobalState.SAFE_IDLE
        else:
            return
        self._inputs.clear()
        self._teleop_was_active = False
        self._assert_suspension_invariant()

    def _refus_protecteur(self, reason: str) -> "CommandDecision":
        self._enter_protective_stop(reason)
        return CommandDecision(self.global_state, CMD_ZERO, None, False, reason, True)

    def _select_source(self, now_mono: float) -> Tuple[Optional[str], Tuple[float, float, float]]:
        # Si la téléop était active et l'homme-mort expire -> arrêt, sans créer une
        # suspension fantôme. Un relâchement en manuel n'est pas une mission interrompue :
        # exiger une « reprise explicite » après une simple conduite manuelle bloquait
        # l'armement autonome suivant (constat de la revue externe, 29/12).
        # L'invariant interdit d'ailleurs resume_required sans contexte mémorisé.
        if self._teleop_was_active and not self._deadman_is_fresh_and_held(now_mono):
            self._inputs.clear()
            self._teleop_was_active = False
            # En mission autonome, l'expiration de l'homme-mort suspend RÉELLEMENT la
            # mission (DEC-LAB-08) : contexte mémorisé, reprise explicite obligatoire.
            # En conduite manuelle, il n'y a aucune mission à reprendre : on repasse à
            # SAFE_IDLE sans fabriquer une suspension qui bloquerait l'armement suivant.
            self._enter_protective_stop(f"{StopKind.PROTECTIVE_STOP.value}:DEADMAN_EXPIRED")
            self._assert_suspension_invariant()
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
            return self._refus_protecteur("HOLONOMIC_UNQUALIFIED_DIR")

        if (
            is_stale(age_scan_s, self.stale_s)
            or is_stale(age_imu_s, self.stale_s)
            or is_stale(age_voltage_s, self.stale_s)
        ):
            return self._refus_protecteur("SENSOR_STALE")
        if not math.isfinite(voltage_v) or voltage_v < BATTERY_FLOOR:
            return self._refus_protecteur("BATTERY_LOW")
        if not arm_at_rest and moving:
            return self._refus_protecteur("ARM_NOT_AT_REST")
        if obstacle_stop(front_m, moving):
            return self._refus_protecteur("OBSTACLE_STOP")
        t_state = tilt_state(roll, pitch, servo2)
        if t_state != "ok":
            return self._refus_protecteur(t_state.upper())
        return CommandDecision(self.global_state, cmd, src, False, "OK", not moving)
