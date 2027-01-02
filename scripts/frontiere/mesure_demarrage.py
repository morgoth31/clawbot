"""mesure_demarrage.py — que devient la simulation pendant le chargement des contrôleurs ?

Chaque seconde, pendant le démarrage : la vitesse de `/clock` par rapport au temps réel (le
facteur temps réel, RTF), et l'âge de chaque mesure dont dépend le garde — odom, scan, imu,
voltage, angles du bras. Un RTF qui s'effondre dit « la simulation ralentit » ; un âge qui
grandit alors que le RTF tient dit « un nœud est mort ou ne publie plus ».

Aucune correction, aucun mouvement : c'est une mesure.
"""
import json
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import Imu, LaserScan
from nav_msgs.msg import Odometry
from std_msgs.msg import Float32, Int32MultiArray

SUJETS = ("odom", "scan", "imu", "voltage", "arm")


class Mesure(Node):
    def __init__(self):
        super().__init__("mesure_demarrage")
        self.sim = None
        self.dernier = {}
        self.compte = {nom: 0 for nom in SUJETS}
        self.create_subscription(Clock, "/clock", self._sur_horloge, 10)
        self.create_subscription(Odometry, "/odom", lambda m: self._vu("odom"), 10)
        # /scan est un flux capteur : BEST_EFFORT. Un abonné RELIABLE ne reçoit rien et le
        # relevé concluait à tort « scan jamais publié » (mesure du 2027-01-02).
        self.create_subscription(LaserScan, "/scan", lambda m: self._vu("scan"),
                                 qos_profile_sensor_data)
        self.create_subscription(Imu, "/imu/data_raw", lambda m: self._vu("imu"), 10)
        self.create_subscription(Float32, "/voltage", lambda m: self._vu("voltage"), 10)
        self.create_subscription(Int32MultiArray, "/arm/servo_angles",
                                 lambda m: self._vu("arm"), 10)

    def _sur_horloge(self, m):
        self.sim = m.clock.sec + m.clock.nanosec * 1e-9
        self.dernier.setdefault("_clock", []).append((time.monotonic(), self.sim))

    def _vu(self, nom):
        self.dernier[nom] = time.monotonic()
        self.compte[nom] += 1


def main():
    dossier = sys.argv[1] if len(sys.argv) > 1 else "/tmp"
    duree = float(sys.argv[2]) if len(sys.argv) > 2 else 240.0
    rclpy.init()
    n = Mesure()
    lignes = []
    debut = time.monotonic()
    precedent = None
    while time.monotonic() - debut < duree:
        fin = time.monotonic() + 1.0
        while time.monotonic() < fin:
            rclpy.spin_once(n, timeout_sec=0.05)
        maintenant = time.monotonic()
        rtf = None
        if n.sim is not None and precedent is not None:
            delta_sim = n.sim - precedent[1]
            delta_reel = maintenant - precedent[0]
            rtf = round(delta_sim / delta_reel, 3) if delta_reel > 0 else None
        if n.sim is not None:
            precedent = (maintenant, n.sim)
        ages = {nom: (round(maintenant - n.dernier[nom], 2) if nom in n.dernier else None)
                for nom in SUJETS}
        ligne = {"t_s": round(maintenant - debut, 1), "rtf": rtf,
                 "sim_s": round(n.sim, 2) if n.sim is not None else None,
                 "ages_s": ages, "compte": dict(n.compte)}
        lignes.append(ligne)
        print(json.dumps(ligne), flush=True)
    with open("%s/mesure_demarrage.json" % dossier, "w", encoding="utf-8") as f:
        json.dump(lignes, f, indent=1)
    n.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
