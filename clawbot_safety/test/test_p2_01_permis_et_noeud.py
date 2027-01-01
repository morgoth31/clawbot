"""P2-01 — ce que les tests de logique ne voyaient pas : le permis publié par le nœud réel."""
import json
import time

import pytest

from clawbot_safety.interlock import (PERMIS_AUTONOME, PERMIS_BLOQUE, RESERVATION_ATTENTE_S,
                                      BaseArmInterlock, Mesures)
from clawbot_safety.safety_core import GlobalState

FRAIS = Mesures(.05, .05, .05, .05, .05)
ARME = GlobalState.ARMED_AUTONOMOUS.value


def pret():
    il = BaseArmInterlock()
    il.observe_base(0.0, 0.0)
    il.observe_bras(True, 0.0)
    return il


@pytest.mark.parametrize("etat", list(GlobalState))
def test_l_interverrouillage_ne_donne_jamais_un_permis(etat):
    assert pret().decision(1.0, FRAIS, False, etat.value,
                           permis_vie=PERMIS_BLOQUE).permis_base == PERMIS_BLOQUE


@pytest.mark.parametrize("vie", ["manual", "autonomous", "autonomous_teleop"])
def test_le_mode_de_l_autorite_est_transmis_tel_quel(vie):
    assert pret().decision(1.0, FRAIS, False, ARME, permis_vie=vie).permis_base == vie


def test_arme_et_bras_range_la_reservation_s_obtient():
    """Interblocage : le garde refuse le bras sans réservation, et la réservation attendait que
    le bras soit déjà sorti."""
    il = pret()
    il.demander_bras(1.0)
    d = il.decision(1.0, FRAIS, False, ARME, PERMIS_AUTONOME)
    assert d.reservation_bras and d.permis_base == PERMIS_BLOQUE


def test_tourner_sur_place_n_est_pas_etre_immobile():
    il = pret()
    il.observe_base(0.0, 1.0, rotation_rad_s=0.3)
    il.demander_bras(2.0)
    d = il.decision(2.0, FRAIS, False, ARME, PERMIS_AUTONOME)
    assert not d.reservation_bras and not d.base_speed_zero


def test_une_odometrie_perimee_ne_prouve_pas_l_immobilite():
    d = pret().decision(5.0, Mesures(3.0, .05, .05, .05, .05), False, ARME, PERMIS_AUTONOME)
    assert d.hold and not d.base_speed_zero


def test_bras_deploye_immobile_garde_sa_reservation():
    il = pret()
    il.commande_bras(1.0)
    il.decision(1.0, FRAIS, False, ARME, PERMIS_AUTONOME)
    il.observe_bras(False, 1.2)
    assert il.decision(60.0, FRAIS, False, ARME, PERMIS_AUTONOME).reservation_bras


def test_reservation_inutilisee_est_rendue():
    il = pret()
    il.demander_bras(1.0)
    il.decision(1.0, FRAIS, False, ARME, PERMIS_AUTONOME)
    d = il.decision(1.1 + RESERVATION_ATTENTE_S, FRAIS, False, ARME, PERMIS_AUTONOME)
    assert not d.reservation_bras and d.permis_base == PERMIS_AUTONOME


def test_une_demande_refusee_est_oubliee():
    il = pret()
    il.observe_base(0.1, 1.0)
    il.demander_bras(1.0)
    il.decision(1.0, FRAIS, False, ARME, PERMIS_AUTONOME)
    il.observe_base(0.0, 1.5)
    assert not il.decision(4.0, FRAIS, False, ARME, PERMIS_AUTONOME).reservation_bras


# ── nœuds réels ─────────────────────────────────────────────────────────────────────────────
rclpy = pytest.importorskip("rclpy")
from nav_msgs.msg import Odometry  # noqa: E402
from rclpy.context import Context  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from sensor_msgs.msg import Imu, LaserScan  # noqa: E402
from std_msgs.msg import Float32, Int32MultiArray, String  # noqa: E402
from std_srvs.srv import Trigger  # noqa: E402

from clawbot_safety.arbitrator import Arbitrator  # noqa: E402
from clawbot_safety.arm_guard_node import ArmGuardNode  # noqa: E402

TRANSPORT = [90, 180, 0, 0, 90, 149]


class Banc:
    def __init__(self, jeton):
        self.ctx = Context()
        rclpy.init(context=self.ctx, domain_id=97, args=[
            "--ros-args", "-p", f"operator_token_file:={jeton}"])
        self.etat = Arbitrator(context=self.ctx, avec_sortie_vitesse=False, nom="safety_state")
        self.garde = ArmGuardNode(context=self.ctx)
        self.n = rclpy.create_node("banc", context=self.ctx)
        self.ex = SingleThreadedExecutor(context=self.ctx)
        for x in (self.etat, self.garde, self.n):
            self.ex.add_node(x)
        p = self.n.create_publisher
        self.p_odom, self.p_scan = p(Odometry, "/odom", 10), p(LaserScan, "/scan", 10)
        self.p_imu, self.p_volt = p(Imu, "/imu/data_raw", 10), p(Float32, "/voltage", 10)
        self.p_arm = p(Int32MultiArray, "/arm/servo_angles", 10)
        self.p_req = p(Int32MultiArray, "/arm/servo_cmd_req", 10)
        self.permis, self.s, self.passees = None, {}, []
        self.n.create_subscription(String, "/safety/reflex_permit",
                                   lambda m: setattr(self, "permis", m.data), 1)
        self.n.create_subscription(String, "/safety/state",
                                   lambda m: setattr(self, "s", json.loads(m.data)), 1)
        self.n.create_subscription(Int32MultiArray, "/arm/servo_cmd_safe",
                                   lambda m: self.passees.append(list(m.data)), 10)
        self.angles, self.wz = list(TRANSPORT), 0.0

    def tourner(self, duree):
        fin = time.monotonic() + duree
        while time.monotonic() < fin:
            maintenant = self.n.get_clock().now().to_msg()
            o = Odometry()
            o.twist.twist.angular.z = self.wz
            self.p_odom.publish(o)
            m = LaserScan(angle_min=-3.14, angle_max=3.14, angle_increment=0.0175,
                          range_min=0.1, range_max=8.0, ranges=[3.0] * 360)
            m.header.stamp = maintenant
            self.p_scan.publish(m)
            i = Imu()
            i.header.stamp = maintenant
            i.linear_acceleration.z = 9.81
            self.p_imu.publish(i)
            self.p_volt.publish(Float32(data=12.0))
            self.p_arm.publish(Int32MultiArray(data=self.angles))
            for _ in range(12):
                self.ex.spin_once(timeout_sec=0.002)

    def appeler(self, nom):
        c = self.n.create_client(Trigger, nom)
        assert c.wait_for_service(3.0)
        f = c.call_async(Trigger.Request())
        fin = time.monotonic() + 3
        while not f.done() and time.monotonic() < fin:
            self.tourner(0.02)
        return f.result()

    def fermer(self):
        for x in (self.etat, self.garde, self.n):
            x.destroy_node()
        rclpy.shutdown(context=self.ctx)


@pytest.fixture
def banc(tmp_path):
    b = Banc(tmp_path / "jeton")
    b.jeton = tmp_path / "jeton"
    yield b
    b.fermer()


def test_cycle_complet_sur_les_noeuds_reels(banc):
    banc.tourner(1.0)
    assert banc.permis == PERMIS_BLOQUE, "au démarrage"
    assert banc.appeler("/safety/complete_pbit").success
    banc.tourner(0.3)
    assert banc.permis == PERMIS_BLOQUE, "désarmé"
    assert banc.s["hold"] is False, "désarmé n'est pas un hold"

    assert not banc.appeler("/safety/arm_autonomous").success, "sans jeton"
    banc.jeton.write_text("jeton-de-test-0123456789")
    assert banc.appeler("/safety/arm_autonomous").success
    assert not banc.jeton.exists(), "le jeton est consommé"
    banc.tourner(0.3)
    assert banc.permis == PERMIS_AUTONOME
    assert not any(t[0] == "/cmd_vel_safe"
                   for t in banc.etat.get_publisher_names_and_types_by_node("safety_state", "/"))

    # La base tourne sur place : le bras est refusé.
    banc.wz = 0.3
    banc.tourner(0.3)
    assert not banc.appeler("/safety/reserver_bras").success
    banc.p_req.publish(Int32MultiArray(data=[2, 170]))
    banc.tourner(0.2)
    assert banc.passees == []

    # Base immobile : réservation, puis commande transmise, base bloquée.
    banc.wz = 0.0
    banc.tourner(0.8)
    assert banc.appeler("/safety/reserver_bras").success
    banc.tourner(0.2)
    assert banc.s["bras_reserve"] and banc.permis == PERMIS_BLOQUE
    banc.p_req.publish(Int32MultiArray(data=[2, 170]))
    banc.tourner(0.2)
    assert banc.passees == [[2, 170]]

    # Bras sorti : pas de hold, réservation conservée.
    banc.angles[1] = 120
    banc.tourner(1.5)
    assert banc.s["hold"] is False and banc.s["bras_reserve"]

    # Retour en transport : la base retrouve son permis.
    banc.angles = list(TRANSPORT)
    banc.tourner(1.3)
    assert not banc.s["bras_reserve"] and banc.permis == PERMIS_AUTONOME


def test_servo_muet_puis_mort_du_noeud(banc):
    banc.tourner(1.0)
    banc.appeler("/safety/complete_pbit")
    banc.jeton.write_text("jeton-de-test-0123456789")
    banc.appeler("/safety/arm_autonomous")
    banc.angles[2] = -1
    banc.tourner(2.4)
    assert banc.s["hold"] is True and "arm" in banc.s["reason"] and banc.permis == PERMIS_BLOQUE

    banc.angles = list(TRANSPORT)
    banc.tourner(1.0)
    banc.appeler("/safety/reserver_bras")
    banc.tourner(0.2)
    banc.ex.remove_node(banc.etat)            # le nœud ne répond plus
    banc.tourner(0.7)
    banc.p_req.publish(Int32MultiArray(data=[2, 170]))
    banc.tourner(0.2)
    assert banc.passees == [], "état périmé : le garde refuse le bras"
