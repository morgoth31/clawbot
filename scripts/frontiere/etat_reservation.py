"""Que dit /safety/state avant, pendant et après une demande de réservation du bras ?

Aucun mouvement n'est demandé : on lit l'état, on appelle `/safety/reserver_bras`, puis on
relit dix secondes. Sert à distinguer trois causes possibles d'un « bras non reserve :
DEMANDE_ENREGISTREE » : base non mesurée immobile, odométrie périmée, ou état qui n'évolue pas.
"""
import json
import sys
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from std_srvs.srv import Trigger


class Etat(Node):
    def __init__(self):
        super().__init__("etat_reservation")
        self.dernier = None
        self.create_subscription(String, "/safety/state", self._sur_etat, 10)

    def _sur_etat(self, m):
        try:
            self.dernier = json.loads(m.data)
        except ValueError:
            self.dernier = {"brut": m.data}


def resume(etat: dict) -> str:
    if not etat:
        return "aucun /safety/state"
    cles = ("mode", "etat", "permis_base", "permis_bras", "bras_reserve", "base_speed_zero",
            "age_odom_s", "age_bras_s", "hold", "motif")
    return " ".join(f"{k}={etat.get(k)}" for k in cles if k in etat)


def main() -> int:
    rclpy.init()
    n = Etat()
    for _ in range(20):
        rclpy.spin_once(n, timeout_sec=0.5)
        if n.dernier:
            break
    print("avant  :", resume(n.dernier), flush=True)
    client = n.create_client(Trigger, "/safety/reserver_bras")
    if not client.wait_for_service(timeout_sec=10.0):
        print("service /safety/reserver_bras absent", file=sys.stderr)
        return 1
    rep = client.call_async(Trigger.Request())
    fin = time.time() + 30
    while time.time() < fin and not rep.done():
        rclpy.spin_once(n, timeout_sec=0.2)
    if rep.done() and rep.result() is not None:
        print(f"reponse: success={rep.result().success} message={rep.result().message}",
              flush=True)
    for i in range(10):
        fin = time.time() + 1.0
        while time.time() < fin:
            rclpy.spin_once(n, timeout_sec=0.2)
        print(f"t+{i + 1}s :", resume(n.dernier), flush=True)
    n.destroy_node()
    rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
