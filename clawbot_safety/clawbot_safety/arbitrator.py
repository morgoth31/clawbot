"""Arbitre réflexe S1 intégré — Revue corrective CB-040 (14 points traités).

Traçabilité : S1-01..09, INV-03..07.
Correctifs clés :
  - Services ROS 2 complets : /safety/complete_pbit, /safety/arm_manual, /safety/arm_autonomous,
    /safety/disarm, /safety/reset_estop.
  - Authentification opérateur fail-closed par jeton lu depuis `operator_token_file` (refus si absent).
  - Homme-mort explicite via `/teleop/deadman` (std_msgs/Bool), jamais déduit de /cmd_vel/teleop.
  - Distinction horodatage d'acquisition (header.stamp) vs réception (clock.now) + horloge monotone.
  - QoS cohérents (`TRANSIENT_LOCAL` + `RELIABLE` sur `/safety/estop` et `/safety/state`).
"""
import functools
import json
import math
import pathlib
import sys
import time
from time import monotonic, perf_counter

import rclpy
from geometry_msgs.msg import Twist
from rcl_interfaces.msg import ParameterDescriptor
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import Imu, LaserScan
from std_msgs.msg import Bool, Float32, Int32MultiArray, String
from std_srvs.srv import Trigger

from .arm_proprioception import ArmProprioception
from .base_proprioception import (
    ImuAttitudeEstimator,
    QualityStatus,
    evaluate_battery,
    evaluate_front_scan,
)
from .safety_core import GlobalState, SafetyAuthority, StopKind, decision_verrouillee
# `decide` reste exposé ici : c'est l'oracle de référence de REQ-SAFETY-014, figé par
# `test_decide*.py`. Le chemin d'exécution du nœud est SafetyAuthority ; cet oracle sert
# à garantir que l'ordre des garde-fous (péremption > obstacle > bascule > tension) ne
# dérive pas silencieusement lors des refontes.
from .thresholds import STALE_S
from .thresholds import decide  # noqa: F401


def _garde_service(methode):
    """Aucun service de sûreté ne peut tuer la boucle d'arbitrage (revue 003, constat 1).

    Une exception d'invariant levée dans un `Trigger` faisait sortir `rclpy.spin()` : le
    robot restait alors sans arbitre et la dernière consigne pouvait survivre côté
    pilote. Ici l'exception verrouille et répond un échec explicite.
    """
    @functools.wraps(methode)
    def enveloppe(self, req, resp):
        # Sous verrou local, le noyau n'est plus jugé fiable : un service qui le muterait
        # répondrait `success=True` pendant que `tick()` reste figé. On refuse sans
        # l'appeler (revue différentielle 004, constat 1).
        if self._verrou_local:
            try:
                resp.success = False
                resp.message = f"verrou local actif : {self._verrou_local}"
            except Exception:
                pass
            return resp
        try:
            return methode(self, req, resp)
        except Exception as exc:                          # noqa: BLE001
            self._verrouiller(f"service:{methode.__name__}:{exc}")
            try:
                resp.success = False
                resp.message = f"defaut interne : {exc}"
            except Exception:
                pass
            return resp
    return enveloppe


CMD_TIMEOUT_S: float = 0.5
# DEC-LAB-09 : au-delà de cette valeur, un écart entre horodatage et horloge n'est pas
# un délai de transport mais un changement de référentiel (temps simulé vs système).
MAX_DELAI_PLAUSIBLE_S: float = 60.0
ENTREES_PAR_DEFAUT = (
    ("teleop", "/cmd_vel/teleop", 100, 0.5),
    ("nav", "/cmd_vel/nav", 50, 0.5),
    ("skill", "/cmd_vel/skill", 40, 0.5),
)
FENETRE_MESURE_S = 10.0


def _lecture_seule():
    return ParameterDescriptor(read_only=True)


def _qos_latched() -> QoSProfile:
    return QoSProfile(
        depth=1,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )


class Arbitrator(Node):
    """Autorité unique S1 de la base, câblée sur SafetyAuthority (BOOT_INHIBITED au démarrage)."""

    def __init__(self, context=None):
        super().__init__("safety_arbitrator", context=context)
        self._horloge = monotonic
        self._horodatages_hors_referentiel = 0
        self._declarer_parametres()

        stale_s = float(self.get_parameter("stale_s").value)
        cmd_timeout_s = float(self.get_parameter("cmd_timeout_s").value)
        token_file = str(self.get_parameter("operator_token_file").value)
        expected_token = self._load_operator_token(token_file)

        # Fail-closed : sans jeton opérateur configuré, sentinelle impossible refusant
        # tout réarmement
        self._operator_auth_configured = expected_token is not None
        # Aucune transition authentifiée ne peut aboutir sans ce jeton : la sentinelle
        # n'est pas un secret, c'est une valeur que personne ne peut présenter.
        self.authority = SafetyAuthority(
            cmd_timeout_s=cmd_timeout_s,
            stale_s=stale_s,
            # `SafetyAuthority` refuse toute transition authentifiée quand le jeton est
            # `None` : une chaîne publique de remplacement passerait `compare_digest` et
            # rouvrirait l'armement (revue différentielle 004, constat 2).
            operator_token=expected_token,
            allow_holonomic_unqualified=False,
        )
        self.imu_est = ImuAttitudeEstimator(max_age_s=stale_s)
        self.arm_prop = ArmProprioception(max_age_s=1.5)

        self._last_scan_ranges = []
        self._last_scan_acq_mono = None
        self._last_volt_v = None
        self._last_volt_mono = None
        self._last_imu = None
        self._estop_hw_active = False
        self._durees = []
        self.derniere_sortie = (0.0, 0.0, 0.0)
        # Verrou local : une fois posé, la consigne reste nulle sans dépendre du noyau.
        self._verrou_local = ""
        self.etat = {
            "state": GlobalState.BOOT_INHIBITED.value,
            "source": None,
            "estop_latched": False,
            "base_speed_zero": True,
            "reason": "BOOT_INHIBITED",
            "max_callback_ms": 0.0,
        }

        self.pub_safe = self.create_publisher(Twist, "/cmd_vel_safe", 10)
        self.pub_hold = self.create_publisher(Bool, "/safety/hold", _qos_latched())
        self.pub_state = self.create_publisher(String, "/safety/state", _qos_latched())

        for nom, entree in self._entrees.items():
            qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
            self.create_subscription(
                Twist, entree["topic"], lambda msg, n=nom: self._on_input(n, msg), qos
            )

        self.create_subscription(Bool, "/teleop/deadman", self._on_deadman, 10)
        self.create_subscription(LaserScan, "/scan", self.on_scan, qos_profile_sensor_data)
        self.create_subscription(Float32, "/voltage", self.on_volt, 10)
        self.create_subscription(Imu, "/imu/data_raw", self.on_imu, 20)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self.on_arm, 10)
        self.create_subscription(Bool, "/safety/estop", self._on_estop, _qos_latched())

        # Services explicites de cycle de vie sûreté (transitions PBIT / READY / ARM / DISARM / RESET)
        self.create_service(Trigger, "/safety/complete_pbit", self._sur_complete_pbit)
        self.create_service(Trigger, "/safety/arm_manual", self._sur_arm_manual)
        self.create_service(Trigger, "/safety/arm_autonomous", self._sur_arm_autonomous)
        self.create_service(Trigger, "/safety/disarm", self._sur_disarm)
        self.create_service(Trigger, "/safety/reset_estop", self._sur_reset_estop)
        # DEC-LAB-08 : reprise explicite après un arrêt protecteur.
        self.create_service(Trigger, "/safety/resume_mission", self._sur_resume_mission)
        # M2 : abandon EXPLICITE d'une mission suspendue, distinct d'un simple arrêt.
        # Sans ce service, aucun appelant ne pouvait signifier « cette mission est
        # abandonnée » : seule la suspension perpétuelle ou le redémarrage existaient.
        self.create_service(Trigger, "/safety/cancel_mission", self._sur_cancel_mission)

        self.create_timer(1.0 / float(self.get_parameter("publish_rate_hz").value), self.tick)

    def _declarer_parametres(self):
        d = _lecture_seule()
        self.declare_parameter("publish_rate_hz", 20.0, d)
        self.declare_parameter("stale_s", STALE_S, d)
        self.declare_parameter("cmd_timeout_s", CMD_TIMEOUT_S, d)
        self.declare_parameter("operator_token_file", "", d)
        self.declare_parameter("inputs.names", [n for n, *_ in ENTREES_PAR_DEFAUT], d)
        self._entrees = {}
        for nom, topic, priorite, timeout in ENTREES_PAR_DEFAUT:
            self.declare_parameter(f"inputs.{nom}.topic", topic, d)
            self.declare_parameter(f"inputs.{nom}.priority", priorite, d)
            self.declare_parameter(f"inputs.{nom}.timeout_s", timeout, d)
            self._entrees[nom] = {"topic": topic, "priority": priorite, "timeout_s": timeout}

    @staticmethod
    def _load_operator_token(path_str: str):
        if not path_str:
            return None
        p = pathlib.Path(path_str)
        if not p.is_file():
            return None
        tok = p.read_text(encoding="utf-8").strip()
        return tok if len(tok) >= 16 else None

    def _now_mono(self) -> float:
        # Horloge injectable : les bancs simulent le temps, le nœud utilise
        # `time.monotonic` par défaut. Sans cette couture, un test qui avance son
        # horloge simulée mesurait en réalité des âges quasi nuls.
        return self._horloge()

    def _estimate_rx_delay(self, header_stamp) -> float:
        """Délai de transport estimé, ou 0 si les horodatages ne partagent pas le
        même référentiel.

        DEC-LAB-09 : le temps simulé (Gazebo, `/clock`) et l'horloge système ne se
        soustraient pas. Avec `use_sim_time`, `get_clock()` suit Gazebo et l'écart est
        un vrai délai ; sans lui, l'écart vaut ~1,8e9 s — un délai de transport de
        57 ans, c'est-à-dire deux référentiels distincts. Dans ce cas on ne calcule
        rien : `on_scan` retombe sur l'instant de réception, qui est TOUJOURS dans le
        référentiel monotone des protections.
        """
        stamp_ns = int(header_stamp.sec) * 1_000_000_000 + int(header_stamp.nanosec)
        if stamp_ns <= 0:
            return 0.0
        now_ns = self.get_clock().now().nanoseconds
        ecart_s = (now_ns - stamp_ns) / 1e9
        if ecart_s < -MAX_DELAI_PLAUSIBLE_S or ecart_s > MAX_DELAI_PLAUSIBLE_S:
            self._horodatages_hors_referentiel += 1
            if self._horodatages_hors_referentiel in (1, 100, 1000):
                self.get_logger().warn(
                    f"horodatage hors référentiel ignoré (écart {ecart_s:.0f} s) : la "
                    "fraîcheur utilise l'horloge monotone locale")
            return 0.0
        return max(0.0, ecart_s)

    def _noter_duree(self, debut: float) -> None:
        duree_ms = (perf_counter() - debut) * 1000.0
        now = self._now_mono()
        self._durees.append((now, duree_ms))
        while self._durees and now - self._durees[0][0] > FENETRE_MESURE_S:
            self._durees.pop(0)

    def max_callback_ms(self) -> float:
        return round(max((d for _, d in self._durees), default=0.0), 3)

    def _appeler_autorite(self, **kwargs):
        """Appelle le noyau d'arbitrage sans laisser mourir la boucle de sûreté.

        Un `RuntimeError` (invariant de suspension violé) est un défaut de conception.
        S'il s'échappait du tick, `rclpy.spin()` s'arrêterait : plus aucun arbitre,
        plus aucune consigne nulle publiée, et le dernier Twist resterait en vigueur
        côté pilote. La décision de repli est construite SANS rappeler le noyau : un
        second appel pourrait lever à nouveau, et une exception dans le `except` ne
        publie aucun zéro (revue externe 002, constat 4).
        """
        try:
            return self.authority.step(**kwargs)
        except Exception as exc:                          # noqa: BLE001
            return self._verrouiller(f"invariant:{exc}")

    def _verrouiller(self, motif: str):
        """Verrouille S1, publie immédiatement zéro, et rend une décision nulle.

        Trois garanties indépendantes, parce qu'une seule ne suffit pas (revue 003) :
          1. un verrou LOCAL (`_verrou_local`) que `tick()` respecte même si le noyau est
             inaccessible : la consigne reste nulle sans dépendre de `SafetyAuthority` ;
          2. une publication immédiate de `Twist()` sur `/cmd_vel_safe` et de `hold=True`,
             sans attendre le prochain tick (50 ms, c'est long à 0,2 m/s) ;
          3. la demande de `SAFETY_LOCK` au noyau, dont l'échec est journalisé mais ne
             empêche ni (1) ni (2).
        """
        # Le premier motif est le seul qui décrive la cause : un défaut en cascade ne doit
        # pas réécrire l'origine du verrou (revue différentielle 004, constat 1).
        if not self._verrou_local:
            self._verrou_local = motif
        try:
            self.get_logger().fatal(f"surete : {motif} ; verrouillage et consigne nulle")
        except Exception:
            pass
        # Chaque publication est indépendante : un éditeur qui lève ne doit pas empêcher
        # l'autre, et l'échec doit être visible (constat 3).
        try:
            self.pub_safe.publish(Twist())
        except Exception as exc:                          # noqa: BLE001
            try:
                self.get_logger().error(f"consigne nulle NON publiee ({exc})")
            except Exception:
                pass
        try:
            self.pub_hold.publish(Bool(data=True))
        except Exception as exc:                          # noqa: BLE001
            try:
                self.get_logger().error(f"hold NON publie ({exc})")
            except Exception:
                pass
        self.derniere_sortie = (0.0, 0.0, 0.0)
        try:
            self.authority.request_stop(StopKind.SAFETY_LOCK, source="arbitre", reason=motif)
        except Exception as exc:                          # noqa: BLE001
            try:
                self.get_logger().error(f"verrouillage noyau impossible ({exc}) : consigne nulle locale")
            except Exception:
                pass
        return decision_verrouillee(motif)

    def _on_deadman(self, msg: Bool) -> None:
        # Tout callback qui touche au noyau est gardé : une exception qui s'échappe d'un
        # abonnement tue `rclpy.spin()` aussi sûrement que depuis le tick.
        try:
            self.authority.update_deadman(bool(msg.data), self._now_mono())
        except Exception as exc:                          # noqa: BLE001
            self._verrouiller(f"callback_deadman:{exc}")

    def _on_input(self, nom: str, msg: Twist) -> None:
        debut = perf_counter()
        cmd = (msg.linear.x, msg.linear.y, msg.angular.z)
        try:
            self.authority.submit_input(nom, cmd, now_mono=self._now_mono())
        except Exception as exc:                          # noqa: BLE001
            self._verrouiller(f"callback_input:{nom}:{exc}")
        self._noter_duree(debut)

    def _on_estop(self, msg: Bool) -> None:
        debut = perf_counter()
        try:
            self._estop_hw_active = bool(msg.data)
            if self._estop_hw_active:
                self.authority.request_stop(StopKind.SAFETY_LOCK, source="topic_estop",
                                            reason="estop_signal")
        except Exception as exc:                          # noqa: BLE001
            self._verrouiller(f"callback_estop:{exc}")
        self._noter_duree(debut)

    @_garde_service
    def _sur_complete_pbit(self, _req, resp):
        healthy = self._sensors_healthy(self._now_mono())
        rep = self.authority.complete_pbit(
            passed=healthy, reason="" if healthy else "pbit_capteurs_non_sains")
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    @_garde_service
    def _sur_arm_manual(self, _req, resp):
        tok = self._load_operator_token(str(self.get_parameter("operator_token_file").value))
        rep = self.authority.arm_operator(requester="operator_t0", mode="manual", auth_token=tok)
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    @_garde_service
    def _sur_arm_autonomous(self, _req, resp):
        tok = self._load_operator_token(str(self.get_parameter("operator_token_file").value))
        rep = self.authority.arm_operator(requester="operator_t0", mode="autonomous", auth_token=tok)
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    @_garde_service
    def _sur_disarm(self, _req, resp):
        rep = self.authority.disarm(source="service_disarm")
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    @_garde_service
    def _sur_cancel_mission(self, _req, resp):
        """Abandon explicite : clôt la suspension, ne relance jamais la mission."""
        rep = self.authority.request_stop(StopKind.MISSION_CANCEL,
                                          source="service_cancel_mission")
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    @_garde_service
    def _sur_resume_mission(self, _req, resp):
        """DEC-LAB-08 : reprise de mission après arrêt protecteur.

        Préconditions validées par S1 avant d'accorder la reprise : pas de verrou
        actif, arrêt protecteur en cours, capteurs sains. Le jeton opérateur est
        lu dans le fichier configuré, comme pour le réarmement du verrou.
        """
        tok = self._load_operator_token(str(self.get_parameter("operator_token_file").value))
        rep = self.authority.resume_mission(
            requester="operator_resume",
            sensors_healthy=self._sensors_healthy(self._now_mono()),
            auth_token=tok,
        )
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    @_garde_service
    def _sur_reset_estop(self, _req, resp):
        tok = self._load_operator_token(str(self.get_parameter("operator_token_file").value))
        rep = self.authority.reset_estop(
            requester="operator_t0",
            hardware_clear=not self._estop_hw_active,
            sensors_healthy=self._sensors_healthy(self._now_mono()),
            auth_token=tok,
        )
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    def on_scan(self, msg: LaserScan) -> None:
        debut = perf_counter()
        now = self._now_mono()
        rx_delay = self._estimate_rx_delay(msg.header.stamp)
        vals = [
            r
            for i, r in enumerate(msg.ranges)
            if abs(msg.angle_min + msg.angle_increment * i) < math.radians(20)
            and msg.range_min < r < msg.range_max
        ]
        self._last_scan_ranges = vals
        self._last_scan_acq_mono = now - max(0.0, rx_delay)
        self._noter_duree(debut)

    def on_volt(self, msg: Float32) -> None:
        debut = perf_counter()
        self._last_volt_v = float(msg.data)
        self._last_volt_mono = self._now_mono()
        self._noter_duree(debut)

    def on_imu(self, msg: Imu) -> None:
        debut = perf_counter()
        now = self._now_mono()
        rx_delay = self._estimate_rx_delay(msg.header.stamp)
        self._last_imu = {
            "quat": (msg.orientation.x, msg.orientation.y, msg.orientation.z, msg.orientation.w),
            "cov0": float(msg.orientation_covariance[0]) if len(msg.orientation_covariance) > 0 else -1.0,
            "accel": (msg.linear_acceleration.x, msg.linear_acceleration.y, msg.linear_acceleration.z),
            "acq": now - rx_delay,
            "rx": now,
        }
        self._noter_duree(debut)

    def on_arm(self, msg: Int32MultiArray) -> None:
        debut = perf_counter()
        now = self._now_mono()
        for idx, raw in enumerate(msg.data[:6], start=1):
            self.arm_prop.record_measured(idx, float(raw), acquired_mono_s=now, received_mono_s=now)
        self._noter_duree(debut)

    def _sensors_healthy(self, now: float) -> bool:
        scan = evaluate_front_scan(self._last_scan_ranges, self._last_scan_acq_mono, now)
        batt = evaluate_battery(self._last_volt_v, self._last_volt_mono, now)
        return scan.status == QualityStatus.VALID and batt.status == QualityStatus.VALID

    def tick(self) -> None:
        debut = perf_counter()
        now = self._now_mono()

        scan = evaluate_front_scan(self._last_scan_ranges, self._last_scan_acq_mono, now)
        batt = evaluate_battery(self._last_volt_v, self._last_volt_mono, now)
        arm_ok, _ = self.arm_prop.is_in_transport_envelope(now)
        s2 = self.arm_prop.get_servo_state(2, now)
        servo2_deg = s2.value_deg if s2.value_deg is not None else -1.0

        if self._last_imu is not None:
            att = self.imu_est.evaluate(
                self._last_imu["quat"],
                self._last_imu["cov0"],
                self._last_imu["accel"],
                self._last_imu["acq"],
                self._last_imu["rx"],
                now,
            )
            roll = att.roll_deg if att.roll_deg is not None else float("nan")
            pitch = att.pitch_deg if att.pitch_deg is not None else float("nan")
            age_imu = att.acquisition_age_s if att.acquisition_age_s is not None else 99.0
        else:
            roll, pitch, age_imu = float("nan"), float("nan"), 99.0

        if self._verrou_local:
            # Verrou local posé par `_verrouiller` : le noyau n'est plus consulté. C'est
            # le seul moyen de garantir zéro quand on ne sait plus ce qu'il contient
            # (revue externe 003, constat 1).
            dec = decision_verrouillee(self._verrou_local)
        else:
            dec = self._appeler_autorite(
                now_mono=now,
                front_m=scan.front_m if scan.front_m is not None else float("nan"),
                roll=roll,
                pitch=pitch,
                servo2=servo2_deg,
                voltage_v=batt.voltage_v if batt.voltage_v is not None else float("nan"),
                age_scan_s=scan.acquisition_age_s if scan.acquisition_age_s is not None else 99.0,
                age_imu_s=age_imu,
                age_voltage_s=batt.acquisition_age_s if batt.acquisition_age_s is not None else 99.0,
                arm_at_rest=arm_ok,
            )

        out = Twist()
        out.linear.x, out.linear.y, out.angular.z = dec.cmd
        self.pub_safe.publish(out)
        self.pub_hold.publish(Bool(data=(dec.reason != "OK")))
        self.derniere_sortie = dec.cmd
        self._noter_duree(debut)

        # Sous verrou local, l'état publié ne relit RIEN du noyau : ses champs décriraient
        # un noyau réputé non fiable et pourraient annoncer `resume_required=False` alors
        # que le robot est verrouillé (revue différentielle 004, constat 1).
        verrou = self._verrou_local
        self.etat = {
            "state": dec.state.value,
            "source": dec.source,
            "estop_latched": dec.estop_latched,
            "base_speed_zero": dec.base_speed_zero,
            "reason": dec.reason,
            # DEC-LAB-08 : la mission est suspendue après un arrêt protecteur tant
            # qu'une reprise explicite n'a pas été accordée. Publié pour que S2 et
            # le superviseur sachent qu'ils ne doivent pas réémettre en boucle.
            "resume_required": True if verrou else self.authority.resume_required,
            "protective_stop": (f"VERROU_LOCAL:{verrou}" if verrou
                                else self.authority.protective_stop_reason or None),
            # Audit : la cause ET la transition qui l'a levée restent lisibles après
            # l'effacement des champs actifs (revue externe 002, constat 5).
            "last_protective_stop": self.authority.last_protective_stop_reason or None,
            "last_suspension_cleared_by": self.authority.last_suspension_cleared_by or None,
            "max_callback_ms": self.max_callback_ms(),
        }
        self.pub_state.publish(String(data=json.dumps(self.etat, sort_keys=True)))

    def on_shutdown(self) -> None:
        for _ in range(3):
            try:
                self.pub_safe.publish(Twist())
            except Exception as exc:
                # Un arrêt nul qui n'est pas publié est un fait de sécurité : il doit
                # laisser une trace. On journalise sans relever (le contexte rclpy peut
                # déjà être fermé) et sans boucler, pour ne pas retarder l'extinction.
                try:
                    self.get_logger().warn(f"publication d'arret nulle impossible : {exc}")
                except Exception:
                    pass
                return
            time.sleep(0.02)


def main():
    rclpy.init(args=sys.argv[1:])
    node = Arbitrator()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.on_shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
    return 0
