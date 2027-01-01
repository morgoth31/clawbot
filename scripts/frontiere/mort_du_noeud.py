"""Mort du nœud d'état en déplacement : délai d'arrêt réel, mesuré dans Gazebo.

On ne mesure pas une décision de code : on mesure **le temps entre la mort du nœud et l'arrêt
effectif de la base**, lu sur `/odom`. C'est ce que verrait un opérateur.
"""
import json
import os
import subprocess
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from std_msgs.msg import String

VITESSE_M_S = 0.10
SEUIL_ARRET = 0.01


class Sonde(Node):
    def __init__(self):
        super().__init__("sonde_mort_du_noeud")
        self.odom = None
        self.vitesse = None
        self.dernier_etat = None
        self.etat_recu_a = None
        self.cmd = Twist()
        self.pub = self.create_publisher(Twist, "/cmd_vel/nav", 10)
        self.create_subscription(Odometry, "/odom", self._odom, qos_profile_sensor_data)
        self.create_subscription(String, "/safety/state", self._etat, 10)
        self.create_timer(0.05, lambda: self.pub.publish(self.cmd))

    def _odom(self, m):
        self.vitesse = abs(m.twist.twist.linear.x) + abs(m.twist.twist.linear.y)
        self.odom = (m.pose.pose.position.x, m.pose.pose.position.y)

    def _etat(self, m):
        self.dernier_etat = m.data
        self.etat_recu_a = time.monotonic()

    def pompe(self, duree):
        fin = time.monotonic() + duree
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.02)


def main():
    dossier = sys.argv[1]
    rclpy.init()
    n = Sonde()
    res = {}

    n.pompe(8.0)
    if n.dernier_etat is None:
        res["erreur"] = "aucun /safety/state : le nœud d'état ne tourne pas"
        _ecrire(dossier, res)
        return

    # La base roule : consigne continue jusqu'à ce que la mesure confirme le mouvement.
    n.cmd.linear.x = VITESSE_M_S
    depart = None
    fin = time.monotonic() + 10.0
    while time.monotonic() < fin:
        rclpy.spin_once(n, timeout_sec=0.02)
        if n.vitesse is not None and n.vitesse > 0.03:
            depart = n.odom
            break
    res["base_en_mouvement"] = depart is not None
    if depart is None:
        res["erreur"] = "la base n'a pas demarre : rien a mesurer"
        _ecrire(dossier, res)
        return

    # Mort du nœud d'état.
    t_kill = time.monotonic()
    subprocess.run(["pkill", "-f", "clawbot_safety/authority"], check=False)
    subprocess.run(["pkill", "-f", "authority_node"], check=False)

    # On continue à publier la consigne : c'est bien le permis expiré qui doit arrêter la base,
    # pas la disparition de la commande.
    arret = None
    t_max = t_kill + 5.0
    while time.monotonic() < t_max:
        rclpy.spin_once(n, timeout_sec=0.02)
        if n.vitesse is not None and n.vitesse <= SEUIL_ARRET:
            arret = time.monotonic() - t_kill
            break
    n.cmd.linear.x = 0.0
    n.pompe(0.5)

    # Aucun état ne doit plus être publié après l'arrêt.
    age_etat = (time.monotonic() - n.etat_recu_a) if n.etat_recu_a else None
    res.update({
        "delai_arret_s": round(arret, 3) if arret is not None else None,
        "arret_observe": arret is not None,
        "age_dernier_etat_s": round(age_etat, 2) if age_etat is not None else None,
        "vitesse_finale_m_s": round(n.vitesse, 4) if n.vitesse is not None else None,
        "etat_dernier": json.loads(n.dernier_etat).get("state") if n.dernier_etat else None,
    })
    _ecrire(dossier, res)


def _ecrire(dossier, res):
    chemin = os.path.join(dossier, "mort-du-noeud.json")
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print(json.dumps(res, ensure_ascii=False))
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
