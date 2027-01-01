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
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, LaserScan
from std_msgs.msg import Bool, Float32, Int32MultiArray, String
from std_srvs.srv import Trigger

from .arm_proprioception import ArmProprioception
from .interlock import BaseArmInterlock, Mesures
from .base_proprioception import (
    ImuAttitudeEstimator,
    QualityStatus,
    evaluate_battery,
    evaluate_front_scan,
)
from .safety_core import GlobalState, SafetyAuthority, StopKind
# `decide` reste exposé ici : c'est l'oracle de référence de REQ-SAFETY-014, figé par
# `test_decide*.py`. Le chemin d'exécution du nœud est SafetyAuthority ; cet oracle sert
# à garantir que l'ordre des garde-fous (péremption > obstacle > bascule > tension) ne
# dérive pas silencieusement lors des refontes.
from .thresholds import STALE_S
from .thresholds import decide  # noqa: F401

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

    def __init__(self, context=None, avec_sortie_vitesse: bool = True,
                 nom: str = "safety_arbitrator"):
        """`avec_sortie_vitesse=False` donne le nœud d'état et de permis de P2-01.

        Ce mode **ne crée aucun éditeur `/cmd_vel_safe`** : l'autorité de vitesse reste au
        réflexe S1 (décision C04). Il publie l'armement, l'état et le permis, et rien d'autre.
        """
        super().__init__(nom, context=context)
        self._avec_sortie = bool(avec_sortie_vitesse)
        self._horloge = monotonic
        self._horodatages_hors_referentiel = 0
        self._declarer_parametres()

        stale_s = float(self.get_parameter("stale_s").value)
        cmd_timeout_s = float(self.get_parameter("cmd_timeout_s").value)
        self.interlock = BaseArmInterlock(stale_s=stale_s)
        self._jeton_unique = (not self._avec_sortie
                              and bool(self.get_parameter("jeton_usage_unique").value))
        token_file = str(self.get_parameter("operator_token_file").value)
        expected_token = self._load_operator_token(token_file)

        # Fail-closed : si aucun jeton opérateur n'est configuré, sentinelle impossible refusant tout réarmement
        self._operator_auth_configured = expected_token is not None
        self.authority = SafetyAuthority(
            cmd_timeout_s=cmd_timeout_s,
            stale_s=stale_s,
            operator_token=expected_token if expected_token is not None else "__UNCONFIGURED_FAIL_CLOSED__",
            allow_holonomic_unqualified=False,
            jeton_obligatoire=not self._avec_sortie,
        )
        self.imu_est = ImuAttitudeEstimator(max_age_s=stale_s)
        self.arm_prop = ArmProprioception(max_age_s=1.5)

        self._last_scan_ranges = []
        self._last_scan_acq_mono = None
        self._last_volt_v = None
        self._last_volt_mono = None
        self._last_imu = None
        self._last_odom_mono = None
        self._last_arm_mono = None
        self._estop_hw_active = False
        self._durees = []
        self.derniere_sortie = (0.0, 0.0, 0.0)
        self.etat = {
            "state": GlobalState.BOOT_INHIBITED.value,
            "source": None,
            "estop_latched": False,
            "base_speed_zero": True,
            "reason": "BOOT_INHIBITED",
            "max_callback_ms": 0.0,
        }

        self.pub_safe = (
            self.create_publisher(Twist, "/cmd_vel_safe", 10) if self._avec_sortie else None
        )
        self.pub_hold = self.create_publisher(Bool, "/safety/hold", _qos_latched())
        self.pub_state = self.create_publisher(String, "/safety/state", _qos_latched())
        # Volatile : un nouveau réflexe ne reçoit pas un ancien permis retenu.
        self.pub_reflex_permit = self.create_publisher(String, "/safety/reflex_permit", 1)

        if self._avec_sortie:
            for nom, entree in self._entrees.items():
                qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE)
                self.create_subscription(
                    Twist, entree["topic"], lambda msg, n=nom: self._on_input(n, msg), qos
                )
        # Vitesse MESURÉE : `base_speed_zero` ne se déduit jamais d'une consigne.
        self.create_subscription(Odometry, "/odom", self.on_odom, qos_profile_sensor_data)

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
        if not self._avec_sortie:
            self.create_subscription(Int32MultiArray, "/arm/servo_cmd_req",
                                     self._on_commande_bras, 10)
            self.create_service(Trigger, "/safety/reserver_bras", self._sur_reserver_bras)
        # DEC-LAB-08 : reprise explicite après un arrêt protecteur.
        self.create_service(Trigger, "/safety/resume_mission", self._sur_resume_mission)

        self.create_timer(1.0 / float(self.get_parameter("publish_rate_hz").value), self.tick)

    def _declarer_parametres(self):
        d = _lecture_seule()
        self.declare_parameter("publish_rate_hz", 20.0, d)
        self.declare_parameter("stale_s", STALE_S, d)
        self.declare_parameter("cmd_timeout_s", CMD_TIMEOUT_S, d)
        self.declare_parameter("operator_token_file", "", d)
        # Nœud d'état seulement : le fichier est effacé avant d'armer. Un jeton laissé en place
        # permettrait à n'importe quel programme d'appeler /safety/arm_autonomous.
        self.declare_parameter("jeton_usage_unique", True, d)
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

    def _jeton_pour_acte(self):
        """Jeton présenté pour un acte d'opérateur (armer, réarmer, reprendre).

        Nœud d'état : le fichier est lu **à cet instant** et effacé avant usage ; s'il ne peut
        pas l'être, l'acte est refusé. L'ancien arbitre garde son comportement.
        """
        chemin = str(self.get_parameter("operator_token_file").value)
        tok = self._load_operator_token(chemin)
        if self._avec_sortie:
            return tok
        if tok is not None and self._jeton_unique:
            try:
                pathlib.Path(chemin).unlink()
            except OSError as exc:
                self.get_logger().error(f"jeton non effaçable, acte refusé : {exc}")
                tok = None
        self.authority._operator_token = tok
        return tok

    def _on_commande_bras(self, _msg) -> None:
        self.interlock.commande_bras(self._now_mono())

    def _sur_reserver_bras(self, _req, resp):
        """Demande du bras avant le premier mouvement. Accordée au cycle suivant si la base est
        mesurée immobile ; l'appelant attend `bras_reserve: true` sur /safety/state."""
        now = self._now_mono()
        immobile = self.interlock.base_immobile_depuis(now)
        if immobile is None or immobile < self.interlock.immobile_duree_s:
            resp.success, resp.message = False, "BASE_EN_MOUVEMENT"
            return resp
        self.interlock.demander_bras(now)
        resp.success, resp.message = True, "DEMANDE_ENREGISTREE"
        return resp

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

    def _on_deadman(self, msg: Bool) -> None:
        self.authority.update_deadman(bool(msg.data), self._now_mono())

    def _on_input(self, nom: str, msg: Twist) -> None:
        debut = perf_counter()
        cmd = (msg.linear.x, msg.linear.y, msg.angular.z)
        self.authority.submit_input(nom, cmd, now_mono=self._now_mono())
        self._noter_duree(debut)

    def _on_estop(self, msg: Bool) -> None:
        debut = perf_counter()
        self._estop_hw_active = bool(msg.data)
        if self._estop_hw_active:
            self.authority.request_stop(StopKind.SAFETY_LOCK, source="topic_estop", reason="estop_signal")
            self.pub_reflex_permit.publish(String(data="blocked"))
        self._noter_duree(debut)

    def _sur_complete_pbit(self, _req, resp):
        healthy = self._sensors_healthy(self._now_mono())
        rep = self.authority.complete_pbit(passed=healthy, reason="" if healthy else "pbit_capteurs_non_sains")
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    def _sur_arm_manual(self, _req, resp):
        tok = self._jeton_pour_acte()
        rep = self.authority.arm_operator(requester="operator_t0", mode="manual", auth_token=tok)
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    def _sur_arm_autonomous(self, _req, resp):
        tok = self._jeton_pour_acte()
        rep = self.authority.arm_operator(requester="operator_t0", mode="autonomous", auth_token=tok)
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    def _sur_disarm(self, _req, resp):
        rep = self.authority.disarm(source="service_disarm")
        self.pub_reflex_permit.publish(String(data="blocked"))
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    def _sur_resume_mission(self, _req, resp):
        """DEC-LAB-08 : reprise de mission après arrêt protecteur.

        Préconditions validées par S1 avant d'accorder la reprise : pas de verrou
        actif, arrêt protecteur en cours, capteurs sains. Le jeton opérateur est
        lu dans le fichier configuré, comme pour le réarmement du verrou.
        """
        tok = self._jeton_pour_acte()
        rep = self.authority.resume_mission(
            requester="operator_resume",
            sensors_healthy=self._sensors_healthy(self._now_mono()),
            auth_token=tok,
        )
        resp.success, resp.message = rep.accepted, rep.reason
        return resp

    def _sur_reset_estop(self, _req, resp):
        tok = self._jeton_pour_acte()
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
        # Un servo muet rend -1 : la trame ne compte pas comme une mesure du bras.
        if len(msg.data) >= 6 and all(v >= 0 for v in msg.data[:6]):
            self._last_arm_mono = now
        self._noter_duree(debut)

    def on_odom(self, msg: Odometry) -> None:
        """Vitesse mesurée de la base. C'est la seule source de `base_speed_zero`."""
        v = msg.twist.twist
        self._last_odom_mono = self._now_mono()
        self.interlock.observe_base(math.hypot(float(v.linear.x), float(v.linear.y)),
                                    self._last_odom_mono, float(v.angular.z))

    def _sensors_healthy(self, now: float) -> bool:
        scan = evaluate_front_scan(self._last_scan_ranges, self._last_scan_acq_mono, now)
        batt = evaluate_battery(self._last_volt_v, self._last_volt_mono, now)
        return scan.status == QualityStatus.VALID and batt.status == QualityStatus.VALID

    def _tick_etat(self, now: float) -> None:
        """Mode P2-01 : armement, état, permis. Aucune vitesse n'est publiée."""
        scan = evaluate_front_scan(self._last_scan_ranges, self._last_scan_acq_mono, now)
        batt = evaluate_battery(self._last_volt_v, self._last_volt_mono, now)
        arm_ok, _ = self.arm_prop.is_in_transport_envelope(now)
        self.interlock.observe_bras(bool(arm_ok), now)

        def age(instant):
            return None if instant is None else now - instant

        mesures = Mesures(
            age_odom_s=age(self._last_odom_mono),
            age_scan_s=scan.acquisition_age_s,
            age_imu_s=age(self._last_imu["acq"]) if self._last_imu is not None else None,
            age_voltage_s=batt.acquisition_age_s,
            age_arm_s=age(self._last_arm_mono))
        dec = self.interlock.decision(
            now, mesures, estop_latche=self.authority.estop_latched,
            etat=self.authority.global_state.value,
            permis_vie=self.authority.permis_reflexe(bool(arm_ok), now))

        self.pub_hold.publish(Bool(data=bool(dec.hold)))
        self.pub_reflex_permit.publish(String(data=dec.permis_base))
        self.etat = {
            "state": self.authority.global_state.value,
            "source": None,
            "estop_latched": self.authority.estop_latched,
            "base_speed_zero": bool(dec.base_speed_zero),
            "reason": dec.motif,
            "hold": bool(dec.hold),
            "motif_hold": dec.motif_hold,
            "bras_reserve": bool(dec.reservation_bras),
            "permis_base": dec.permis_base,
            "invalider_commandes_base": bool(dec.invalider_commandes_base),
            "resume_required": self.authority.resume_required,
            "protective_stop": self.authority.protective_stop_reason or None,
            "max_callback_ms": self.max_callback_ms(),
        }
        self.pub_state.publish(String(data=json.dumps(self.etat, sort_keys=True)))

    def tick(self) -> None:
        debut = perf_counter()
        now = self._now_mono()
        if not self._avec_sortie:
            self._tick_etat(now)
            self._noter_duree(debut)
            return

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

        dec = self.authority.step(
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

        self.etat = {
            "state": dec.state.value,
            "source": dec.source,
            "estop_latched": dec.estop_latched,
            "base_speed_zero": dec.base_speed_zero,
            "reason": dec.reason,
            # DEC-LAB-08 : la mission est suspendue après un arrêt protecteur tant
            # qu'une reprise explicite n'a pas été accordée. Publié pour que S2 et
            # le superviseur sachent qu'ils ne doivent pas réémettre en boucle.
            "resume_required": self.authority.resume_required,
            "protective_stop": self.authority.protective_stop_reason or None,
            "max_callback_ms": self.max_callback_ms(),
        }
        self.pub_state.publish(String(data=json.dumps(self.etat, sort_keys=True)))
        self.pub_reflex_permit.publish(String(data=self.authority.permis_reflexe(arm_ok, now)))

    def on_shutdown(self) -> None:
        if self.pub_safe is None:
            return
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
