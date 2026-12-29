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
import functools
import hmac
import math
import threading
from typing import Dict, Optional, Tuple

from .thresholds import BATTERY_FLOOR, STALE_S, is_stale, obstacle_stop, tilt_state

CMD_ZERO: Tuple[float, float, float] = (0.0, 0.0, 0.0)
FORBIDDEN_RESET_REQUESTERS = frozenset({"", "hermes", "s2", "mcp", "voice", "teleop", "llm"})


def _synchronise(methode):
    """Sérialise les transitions de l'autorité (revue L17 §7 / M1-M2 constat 8).

    La vérification d'un jeton, la lecture de l'état S1 et la transition forment une
    seule transaction : sans ce verrou, deux fils (callback action + minuterie 20 Hz)
    peuvent lire le même état et écrire deux transitions contradictoires, ce qui est
    exactement la fenêtre TOCTOU qui permet d'armer pendant un arrêt.
    Le verrou est réentrant : `submit_input` appelle `update_deadman`, `step` appelle
    `_select_source`, sans se bloquer lui-même.
    """
    @functools.wraps(methode)
    def enveloppe(self, *args, **kwargs):
        with self._lock:
            return methode(self, *args, **kwargs)
    return enveloppe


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


def decision_verrouillee(motif: str) -> "CommandDecision":
    """Décision de repli d'un arbitre qui a perdu son noyau : zéro, verrouillé.

    Elle ne depend d'aucun état interne, précisément parce qu'on l'emploie quand cet
    état n'est plus digne de confiance (invariant violé, exception inattendue).
    """
    return CommandDecision(GlobalState.FAULT_LATCHED, CMD_ZERO, None, True,
                           f"FAULT_LATCHED:{motif}", True)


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
        # Toutes les transitions publiques passent par ce verrou (voir `_synchronise`).
        self._lock = threading.RLock()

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

    def _reset_deadman(self) -> None:
        """Oublie l'état de la gâchette : une nouvelle session repart d'une gâchette
        jamais tenue. Sans cela, un `Bool(False)` de manette reçu au premier battement
        après un réarmement désarmait la base alors que l'opérateur n'avait rien
        relâché (revue externe 002, constat 1)."""
        self._deadman_held = False
        self._deadman_stamp = None

    def _authenticate_operator(self, requester: str, auth_token: Optional[str]) -> Tuple[bool, str]:
        req = (requester or "").strip().lower()
        if req in FORBIDDEN_RESET_REQUESTERS:
            return False, f"demandeur interdit: {requester!r}"
        # Fail-closed : sans jeton configuré, AUCUNE transition authentifiée n'est
        # possible. Une autorité construite par défaut sans jeton n'est pas une
        # autorité permissive, c'est une autorité qui refuse (revue externe 002, constat 3).
        if self._operator_token is None or not str(self._operator_token).strip():
            return False, "aucun jeton operateur configure : transitions authentifiees refusees"
        if not auth_token or not hmac.compare_digest(auth_token, self._operator_token):
            return False, "jeton operateur invalide ou absent"
        return True, "ok"

    @_synchronise
    def complete_pbit(self, passed: bool, reason: str = "") -> AuthorityReply:
        if self.estop_latched:
            return AuthorityReply(False, f"verrou actif ({self.latch_reason})")
        # L'état est contrôlé AVANT la branche d'échec (revue M1/M2, constat 5) : un PBIT
        # lancé par erreur en pleine mission ne doit pas verrouiller une mission en cours,
        # et un PBIT raté ne doit pas laisser une suspension ouverte derrière le verrou.
        autorises = {GlobalState.BOOT_INHIBITED, GlobalState.SELF_TEST,
                     GlobalState.READY_DISARMED}
        if self.global_state == GlobalState.SAFE_IDLE and not self.resume_required:
            autorises.add(GlobalState.SAFE_IDLE)
        if self.global_state not in autorises:
            return AuthorityReply(False, f"pbit refuse en etat {self.global_state.value}")
        if not passed:
            self.estop_latched = True
            self.latch_reason = reason or "pbit_echec"
            self._inputs.clear()
            self._teleop_was_active = False
            self._reset_deadman()
            # Le verrou remplace la suspension : garder les deux fabriquerait l'état
            # « suspendu sans contexte » qui interdit toute reprise ultérieure.
            self._clear_protective_suspension("pbit_echec")
            self.global_state = GlobalState.FAULT_LATCHED
            return AuthorityReply(False, self.latch_reason)
        # Un PBIT réussi ouvre une session neuve : la suspension antérieure est close
        # explicitement, avec trace, jamais reprise en silence.
        self.global_state = GlobalState.READY_DISARMED
        self._inputs.clear()
        self._teleop_was_active = False
        self._reset_deadman()
        self._clear_protective_suspension("complete_pbit")
        return AuthorityReply(True, "READY_DISARMED")

    @_synchronise
    def arm_operator(self, requester: str, mode: str, auth_token: Optional[str] = None) -> AuthorityReply:
        ok, msg = self._authenticate_operator(requester, auth_token)
        if not ok:
            return AuthorityReply(False, f"armement refuse: {msg}")
        # Liste blanche, pas liste noire (revue externe 002, constat 2) : SELF_TEST et
        # STOPPING n'autorisent aucun armement. La bascule directe entre états armés est
        # conservée : elle est le chemin nominal de l'opérateur (manuel <-> autonome).
        if self.estop_latched or self.global_state not in (
            GlobalState.READY_DISARMED,
            GlobalState.SAFE_IDLE,
            GlobalState.ARMED_MANUAL,
            GlobalState.ARMED_AUTONOMOUS,
        ):
            return AuthorityReply(False, f"armement refuse en etat {self.global_state.value}")
        if mode == "manual":
            # Reprise en main EXPLICITE pendant une suspension : l'opérateur, authentifié,
            # clôt la mission suspendue (trace `arm_manual`) au lieu de la laisser armée
            # derrière un déplacement manuel (revue M1/M2, constat 2).
            if self.resume_required:
                self._clear_protective_suspension("arm_manual")
            self.global_state = GlobalState.ARMED_MANUAL
        elif mode == "autonomous":
            # Aucune reprise implicite : une mission suspendue ne se réarme pas en
            # autonome, elle se reprend par `resume_mission` (DEC-LAB-08).
            if self.resume_required:
                return AuthorityReply(
                    False,
                    "armement autonome refuse : reprise explicite requise (/safety/resume_mission)")
            self.global_state = GlobalState.ARMED_AUTONOMOUS
        else:
            return AuthorityReply(False, f"mode inconnu: {mode!r}")
        self._inputs.clear()
        self._teleop_was_active = False
        self._reset_deadman()
        # Nouvelle session de mouvement : la cause du dernier arrêt reste dans
        # `last_protective_stop_reason` (audit), mais ne qualifie plus l'état courant.
        self.protective_stop_reason = ""
        return AuthorityReply(True, self.global_state.value)

    @_synchronise
    def disarm(self, source: str = "operator") -> AuthorityReply:
        return self.request_stop(StopKind.OP_STOP, source=source, reason="disarm")

    @_synchronise
    def request_stop(self, kind: StopKind, source: str, reason: str = "") -> AuthorityReply:
        self._inputs.clear()
        self._teleop_was_active = False
        self._reset_deadman()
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

    @_synchronise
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
        self._reset_deadman()
        self.global_state = GlobalState.READY_DISARMED
        # Nouvelle session : la suspension de la session précédente est close, jamais
        # reprise. Le retour se fait par READY_DISARMED, jamais vers un état armé.
        self._clear_protective_suspension("reset_estop")
        return AuthorityReply(True, "READY_DISARMED")

    @_synchronise
    def resume_mission(
        self,
        requester: str,
        sensors_healthy: bool,
        auth_token: Optional[str] = None,
    ) -> AuthorityReply:
        """DEC-LAB-08 : reprise explicite après un arrêt protecteur.

        Refusée si l'authentification échoue, si aucun arrêt protecteur n'est en
        cours, si un verrou est actif, si l'autorité n'est pas dans l'état suspendu
        attendu, ou si S1 n'a pas validé les préconditions (capteurs sains). La
        mission ne reprend jamais d'elle-même, et jamais vers un état deviné : la
        cible est le contexte mémorisé, sans valeur de repli.
        """
        ok, msg = self._authenticate_operator(requester, auth_token)
        if not ok:
            return AuthorityReply(False, f"reprise refusee: {msg}")
        if self.estop_latched or self.global_state == GlobalState.FAULT_LATCHED:
            return AuthorityReply(False, "reprise refusee: verrou actif")
        if not self.resume_required or self._armed_before_protective is None:
            return AuthorityReply(False, "aucun arret protecteur en cours")
        if self.global_state != GlobalState.SAFE_IDLE:
            # Aucun repli : une reprise depuis un état armé (manuel compris) ressusciterait
            # une trajectoire pendant que l'opérateur conduit le robot (revue, constat 4).
            return AuthorityReply(
                False, f"reprise refusee en etat {self.global_state.value} : SAFE_IDLE attendu")
        if not sensors_healthy:
            return AuthorityReply(False, "capteurs non sains : reprise refusee")

        cible = self._armed_before_protective
        self._inputs.clear()
        self._teleop_was_active = False
        self._reset_deadman()
        # Chemin unique de levée de suspension : trace d'audit `resume_mission`.
        self._clear_protective_suspension("resume_mission")
        self.global_state = cible
        return AuthorityReply(True, f"REPRISE:{self.global_state.value}")

    @_synchronise
    def update_deadman(self, held: bool, now_mono: float) -> None:
        """Met à jour l'état explicite de l'homme-mort (séparé de /cmd_vel/teleop).

        Le relâchement explicite suit EXACTEMENT le même chemin que l'expiration
        (revue M1/M2, constat 3) : en mission autonome, il suspend la mission et
        exige une reprise ; en conduite manuelle, il ramène à SAFE_IDLE sans créer
        de suspension fantôme. Un relâchement hors état armé n'a aucun effet.
        """
        # La gâchette était-elle réellement tenue ET fraîche AVANT ce message ? Un
        # `Bool(False)` de manette au premier battement d'une session neuve ne doit pas
        # désarmer la base : ce n'est pas un relâchement, c'est un silence qui précède.
        tenue_fraiche = self._deadman_is_fresh_and_held(now_mono)
        self._deadman_held = bool(held)
        self._deadman_stamp = float(now_mono)
        if self._deadman_held or self.estop_latched:
            return
        if self.global_state not in (GlobalState.ARMED_MANUAL, GlobalState.ARMED_AUTONOMOUS):
            return
        # En autonome, seul un relâchement qui suit une intervention téléop réelle
        # concerne la mission : une gâchette qu'on n'a jamais tenue n'interrompt rien.
        if self.global_state == GlobalState.ARMED_AUTONOMOUS and not self._teleop_was_active:
            return
        # Asymétrie assumée (revue 003, constat 3) : en autonome, une gâchette tenue SANS
        # consigne téléop qui expire suspend la mission (fail-safe) alors qu'un relâchement
        # explicite est ignoré (aucune intervention n'a eu lieu). Ce n'est pas un
        # mouvement dangereux : c'est une suspension de trop, jamais une de moins.
        if tenue_fraiche or self._teleop_was_active:
            self._enter_protective_stop(f"{StopKind.PROTECTIVE_STOP.value}:DEADMAN_RELEASED")

    def _deadman_is_fresh_and_held(self, now_mono: float) -> bool:
        if not self._deadman_held or self._deadman_stamp is None:
            return False
        age = now_mono - self._deadman_stamp
        return 0.0 <= age <= self.cmd_timeout_s

    @_synchronise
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
        # ignorées jusqu'à reprise explicite.
        if self.resume_required and source != "teleop":
            return
        if source == "teleop" and deadman is not None:
            self.update_deadman(deadman, now_mono)
        if source == "teleop" and not self._deadman_is_fresh_and_held(now_mono):
            return
        # Un flux de commande n'arme JAMAIS : l'armement est une transition
        # authentifiée (`arm_operator`). Accepter `SAFE_IDLE -> ARMED_MANUAL` sur simple
        # publication téléop permettait à n'importe quel nœud du domaine de faire rouler
        # la base sans jeton (revue externe M1/M2, constat 1).
        if self.global_state not in (GlobalState.ARMED_MANUAL, GlobalState.ARMED_AUTONOMOUS):
            return
        # Conversion AVANT de marquer la téléop active : si la consigne n'est pas
        # convertible, aucune trace d'activité ne doit subsister (revue 002, constat 6).
        cmd_f = tuple(float(v) for v in cmd)
        if source == "teleop":
            self._teleop_was_active = True
        self._inputs[source] = {"cmd": cmd_f, "stamp": float(now_mono)}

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
            # La cause est publiée aussi en manuel : sans elle, /safety/state affichait un
            # arrêt sans motif 50 ms après le défaut (revue M1/M2, constat 6).
            self.protective_stop_reason = reason
            self.global_state = GlobalState.SAFE_IDLE
        else:
            return
        self._inputs.clear()
        self._teleop_was_active = False
        self._reset_deadman()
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
        # Perte de la manette : couvre les deux cas — une commande téléop était active,
        # ou la gâchette était tenue sans que le joystick n'ait bougé. Sans le second cas,
        # une coupure radio en `ARMED_MANUAL` laissait la base armée indéfiniment
        # (revue externe 002, constat 1/Q4).
        if ((self._teleop_was_active or self._deadman_held)
                and not self._deadman_is_fresh_and_held(now_mono)):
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
            # Défense en profondeur (revue M1/M2, constat 7) : même si un chemin
            # oubliait de filtrer en amont, aucune source de mission n'est retenue
            # pendant une suspension. Une seule barrière ne suffit pas pour une
            # propriété de sûreté.
            if self.resume_required and src != "teleop":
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

    @_synchronise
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
            # Une consigne non finie est un défaut de commande, pas un cas nominal :
            # elle passe par le même refus protecteur que les autres garde-fous
            # (revue M1/M2, constat 6), au lieu de laisser la mission continuer.
            return self._refus_protecteur("NON_FINITE_CMD")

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
