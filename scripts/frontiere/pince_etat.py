"""Reproduit l'échec du premier geste de `./clawbot pince`, avec l'état COMPLET du garde.

Séquence identique à la commande : lire l'état, envoyer la pose de transport à
`arm_controller` (c'est l'étape `degagement` du scénario), puis rendre le résultat de l'action
et tous les `/safety/state` reçus pendant l'attente — sans filtre, pour que le motif du refus
soit lisible.
"""
import json
import math
import sys
import time

import rclpy
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionClient
from rclpy.node import Node
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectoryPoint

AXES = [f"arm_joint{i}" for i in range(1, 6)]
TRANSPORT = (0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0)


class Sonde(Node):
    def __init__(self):
        super().__init__("pince_etat")
        self.etats = []
        self.create_subscription(String, "/safety/state", self._etat, 10)
        self.bras = ActionClient(self, FollowJointTrajectory,
                                 "arm_controller/follow_joint_trajectory")

    def _etat(self, m):
        try:
            self.etats.append(json.loads(m.data))
        except ValueError:
            self.etats.append({"brut": m.data})

    def attendre(self, s):
        fin = time.monotonic() + s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)


def main() -> int:
    rclpy.init()
    n = Sonde()
    n.attendre(2.0)
    print("etat initial :", json.dumps(n.etats[-1], ensure_ascii=False) if n.etats else "aucun",
          flush=True)
    if not n.bras.wait_for_server(timeout_sec=30.0):
        print("arm_controller absent", flush=True)
        return 1
    but = FollowJointTrajectory.Goal()
    but.trajectory.joint_names = AXES
    point = JointTrajectoryPoint()
    point.positions = list(TRANSPORT)
    point.time_from_start.sec = 3
    but.trajectory.points = [point]
    n.etats.clear()
    envoi = n.bras.send_goal_async(but)
    fin = time.monotonic() + 120
    while time.monotonic() < fin and not envoi.done():
        rclpy.spin_once(n, timeout_sec=0.05)
    if not envoi.done() or not envoi.result().accepted:
        print("but refuse par le serveur", flush=True)
        return 1
    suivi = envoi.result().get_result_async()
    pendant = []
    fin = time.monotonic() + 120
    while time.monotonic() < fin and not suivi.done():
        rclpy.spin_once(n, timeout_sec=0.05)
        if n.etats:
            dernier = n.etats[-1]
            if not pendant or pendant[-1] != dernier:
                pendant.append(dernier)
    r = suivi.result().result if suivi.done() else None
    print(f"resultat : code={getattr(r, 'error_code', '?')} "
          f"texte={getattr(r, 'error_string', '?')!r}", flush=True)
    print(f"etats pendant l'attente : {len(pendant)} distincts, {len(n.etats)} recus", flush=True)
    for etat in pendant[:6]:
        print("  ", json.dumps(etat, ensure_ascii=False), flush=True)
    n.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
