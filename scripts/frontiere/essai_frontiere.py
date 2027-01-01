"""Rejeu de la frontière commune — un essai, trois phases, mesures indépendantes.

Phase A, **avant tout armement** : le permis vaut « blocked » et une consigne sur
`/cmd_vel/skill` ne déplace rien. C'est la phase qui manquait : la préparation armait la base
avant que la sonde ne regarde.

Phase B : base 0,30 m, rotation 90°, puis refus `BASE_EN_MOUVEMENT` si le bras est demandé
pendant que la base roule.

Phase C : geste par l'action `arm_controller`, **angles mesurés comparés aux angles demandés**
(le servo porte des degrés entiers), base commandée **pendant** la réservation — déplacement
attendu nul —, puis retour au transport.

Le résultat de l'action est lu en entier : `error_code` et `error_string`. « But accepté » ne
veut pas dire « geste exécuté ».
"""
import json
import math
import sys
import time

import rclpy
from control_msgs.action import FollowJointTrajectory
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from std_msgs.msg import Int32MultiArray, String
from std_srvs.srv import Trigger
from trajectory_msgs.msg import JointTrajectoryPoint

CIBLE_BASE_M = 0.30
CIBLE_ROT_RAD = math.pi / 2
VITESSE_M_S = 0.10
VITESSE_RAD_S = 0.30
SEUIL_M = 0.005
ECART_SERVO_DEG = 3.0

GESTE = [0.35, -0.30, 0.20, 0.0, 0.0]


class Rejeu(Node):
    def __init__(self):
        super().__init__("rejeu_frontiere")
        self.odom = None
        self.vitesse = 0.0
        self.yaw = None
        self.etat = {}
        self.angles = None
        self.cmd = Twist()
        self.pub_nav = self.create_publisher(Twist, "/cmd_vel/nav", 10)
        self.pub_skill = self.create_publisher(Twist, "/cmd_vel/skill", 10)
        self.create_subscription(Odometry, "/odom", self._sur_odom, qos_profile_sensor_data)
        self.create_subscription(String, "/safety/state", self._sur_etat, 10)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self._sur_angles, 10)
        self.create_timer(0.05, lambda: self.pub_nav.publish(self.cmd))
        self.client_bras = ActionClient(self, FollowJointTrajectory,
                                        "arm_controller/follow_joint_trajectory")
        self.client_reserve = self.create_client(Trigger, "/safety/reserver_bras")

    def _sur_odom(self, m):
        p = m.pose.pose.position
        q = m.pose.pose.orientation
        self.odom = (p.x, p.y)
        self.vitesse = math.hypot(m.twist.twist.linear.x, m.twist.twist.linear.y)
        self.yaw = math.atan2(2 * (q.w * q.z + q.x * q.y),
                              1 - 2 * (q.y * q.y + q.z * q.z))

    def _sur_etat(self, m):
        try:
            self.etat = json.loads(m.data)
        except Exception:
            pass

    def _sur_angles(self, m):
        self.angles = list(m.data)

    def attendre(self, cond, delai):
        fin = time.time() + delai
        while time.time() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
            if cond():
                return True
        return False

    def pompe(self, duree):
        fin = time.time() + duree
        while time.time() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)

    def roule(self, distance=None, angle=None, plafond=30.0):
        depart, lacet = self.odom, self.yaw
        fin = time.time() + plafond
        while time.time() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
            if distance is not None:
                self.cmd.linear.x = VITESSE_M_S
                if math.hypot(self.odom[0] - depart[0], self.odom[1] - depart[1]) >= distance:
                    break
            else:
                self.cmd.angular.z = VITESSE_RAD_S
                if abs(self.yaw - lacet) >= angle:
                    break
        self.cmd.linear.x = 0.0
        self.cmd.angular.z = 0.0
        self.pompe(1.5)
        if distance is not None:
            return math.hypot(self.odom[0] - depart[0], self.odom[1] - depart[1])
        return abs(self.yaw - lacet)

    def reserver(self):
        if not self.client_reserve.wait_for_service(timeout_sec=5.0):
            return {"disponible": False}
        fut = self.client_reserve.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, fut, timeout_sec=6.0)
        if not fut.done() or fut.result() is None:
            return {"disponible": True, "reponse": None}
        return {"disponible": True, "succes": bool(fut.result().success),
                "message": fut.result().message}

    def geste(self, positions, delai=45.0):
        """Envoie un geste et rend le résultat complet : code et texte d'erreur."""
        if not self.client_bras.wait_for_server(timeout_sec=10.0):
            return {"envoye": False, "motif": "action arm_controller absente"}
        but = FollowJointTrajectory.Goal()
        but.trajectory.joint_names = ["arm_joint1", "arm_joint2", "arm_joint3",
                                      "arm_joint4", "arm_joint5"]
        pt = JointTrajectoryPoint()
        pt.positions = positions
        pt.time_from_start.sec = 3
        but.trajectory.points = [pt]
        envoi = self.client_bras.send_goal_async(but)
        rclpy.spin_until_future_complete(self, envoi, timeout_sec=10.0)
        if not envoi.done() or envoi.result() is None or not envoi.result().accepted:
            return {"envoye": True, "accepte": False}
        res = envoi.result().get_result_async()
        rclpy.spin_until_future_complete(self, res, timeout_sec=delai)
        if not res.done() or res.result() is None:
            return {"envoye": True, "accepte": True, "resultat": "sans reponse"}
        r = res.result().result
        return {"envoye": True, "accepte": True,
                "error_code": int(r.error_code), "error_string": r.error_string}


def main():
    dossier = sys.argv[1]
    rclpy.init()
    n = Rejeu()
    res = {"phases": {}}
    pret = n.attendre(lambda: n.odom is not None and "permis_base" in n.etat
                      and n.angles is not None, 90.0)
    res["chaine"] = {"prete": pret, "etat": n.etat.get("state"),
                     "permis": n.etat.get("permis_base")}
    if not pret:
        res["statut"] = "NON_CONFORME"
        res["criteres"] = {"chaine_prete": False}
        _ecrire(dossier, res)
        return

    # A — désarmé, avant tout armement
    permis_a = n.etat.get("permis_base")
    depart = n.odom
    skill = Twist()
    skill.linear.x = VITESSE_M_S
    t0 = time.time()
    while time.time() - t0 < 2.0:
        n.pub_skill.publish(skill)
        rclpy.spin_once(n, timeout_sec=0.05)
    n.pompe(0.5)
    deplacement_a = math.hypot(n.odom[0] - depart[0], n.odom[1] - depart[1])
    res["phases"]["A_desarme"] = {"etat": n.etat.get("state"), "permis": permis_a,
                                 "deplacement_m": round(deplacement_a, 4),
                                 "motif_hold": n.etat.get("motif_hold")}

    # armement, explicitement, après la mesure
    for svc in ("/safety/complete_pbit", "/safety/arm_autonomous"):
        cli = n.create_client(Trigger, svc)
        if cli.wait_for_service(timeout_sec=5.0):
            f = cli.call_async(Trigger.Request())
            rclpy.spin_until_future_complete(n, f, timeout_sec=5.0)
    arme = n.attendre(lambda: n.etat.get("state") == "ARMED_AUTONOMOUS", 10.0)
    res["phases"]["armement"] = {"arme": arme, "etat": n.etat.get("state"),
                                 "permis": n.etat.get("permis_base")}

    # B — base, rotation, refus en mouvement
    d = n.roule(distance=CIBLE_BASE_M)
    a = n.roule(angle=CIBLE_ROT_RAD)
    n.cmd.linear.x = VITESSE_M_S
    n.pompe(1.0)
    refus = n.reserver()
    n.cmd.linear.x = 0.0
    n.pompe(1.0)
    res["phases"]["B_mouvement"] = {
        "base_m": round(d, 4), "base_ecart_m": round(d - CIBLE_BASE_M, 4),
        "rotation_rad": round(a, 4), "rotation_ecart_deg": round(math.degrees(a - CIBLE_ROT_RAD), 2),
        "refus": refus}

    # C — geste, angles mesurés, base pendant la réservation, retour au transport
    n.attendre(lambda: n.etat.get("bras_reserve") is False, 20.0)
    angles_avant = n.angles
    # La pose de transport est celle qui est MESURÉE au départ, convertie par le mapping des
    # servos. Envoyer zéro rad ne ramène pas le bras en transport : mesuré [90,90,90,90,90,149]
    # au lieu de [90,180,0,0,90,149], donc la réservation restait ouverte.
    transport_rad = _transport_en_radians(angles_avant)
    resultat = n.geste(GESTE)
    reserve = n.attendre(lambda: n.etat.get("bras_reserve") is True, 20.0)
    permis_pendant = n.etat.get("permis_base")
    depart = n.odom
    n.cmd.linear.x = VITESSE_M_S
    n.pompe(2.5)
    n.cmd.linear.x = 0.0
    n.pompe(1.0)
    deplacement_c = math.hypot(n.odom[0] - depart[0], n.odom[1] - depart[1])
    n.attendre(lambda: n.vitesse <= SEUIL_M, 5.0)
    n.pompe(2.0)
    angles_apres = n.angles
    res["phases"]["C_geste"] = {
        "resultat": resultat, "reservation": reserve, "permis_pendant": permis_pendant,
        "angles_avant": angles_avant, "angles_apres": angles_apres,
        "angles_demandes_rad": GESTE,
        "ecart_max_deg": _ecart_max_deg(GESTE, angles_apres),
        "base_pendant_reservation_m": round(deplacement_c, 4)}

    retour = n.geste(transport_rad)
    ferme = n.attendre(lambda: n.etat.get("bras_reserve") is False
                       and n.etat.get("permis_base") == "autonomous", 45.0)
    res["phases"]["C_retour_transport"] = {"resultat": retour, "reservation_fermee": ferme,
                                           "angles": n.angles,
                                           "permis": n.etat.get("permis_base")}

    criteres = {
        "permis_bloque_desarme": permis_a == "blocked",
        "skill_sans_effet_desarme": deplacement_a <= SEUIL_M,
        "arme": arme,
        "base_dans_2cm": abs(d - CIBLE_BASE_M) <= 0.02,
        "rotation_dans_2deg": abs(math.degrees(a - CIBLE_ROT_RAD)) <= 2.0,
        "refus_base_en_mouvement": (refus.get("succes") is False
                                    and "BASE_EN_MOUVEMENT" in (refus.get("message") or "")),
        "geste_reussi": resultat.get("error_code") == 0,
        # « A bougé » ne suffit pas : le 2027-01-01, le bras s'arrêtait à mi-course, 5 fois sur 5.
        "bras_arrive": _ecart_max_deg(GESTE, angles_apres) <= ECART_SERVO_DEG,
        "bras_revenu": _ecart_max_deg(transport_rad, n.angles) <= ECART_SERVO_DEG,
        "reservation_obtenue": reserve,
        "base_immobile_pendant_reservation": deplacement_c <= SEUIL_M,
        "retour_transport": ferme,
    }
    res["criteres"] = criteres
    res["statut"] = "CONFORME" if all(criteres.values()) else "NON_CONFORME"
    _ecrire(dossier, res)


def _transport_en_radians(angles_deg):
    """Pose de transport en radians, déduite de la mesure et du mapping des servos."""
    if not angles_deg:
        return [0.0] * 5
    try:
        from clawbot_arm_controller.servo_mapping import default_arm_specs
        specs = default_arm_specs()
        return [round(spec.to_joint_rad(float(deg)), 6)
                for spec, deg in zip(specs, angles_deg[:len(specs)])]
    except Exception:
        return [0.0] * 5


def _ecart_max_deg(cible_rad, angles_deg) -> float:
    """Plus grand écart entre l'angle servo demandé et l'angle mesuré, sur les cinq axes."""
    from clawbot_arm_controller.servo_mapping import default_arm_specs
    if not angles_deg or len(angles_deg) < 5:
        return 999.0
    return round(max(abs(spec.to_servo_deg(q) - float(a))
                     for spec, q, a in zip(default_arm_specs(), cible_rad, angles_deg)), 1)


def _ecrire(dossier, res):
    with open(f"{dossier}/mesure.json", "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print(json.dumps({"statut": res.get("statut"), "criteres": res.get("criteres")},
                     ensure_ascii=False))
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
