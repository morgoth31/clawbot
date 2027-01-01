"""La chaîne est-elle prête ? Une seule question : /safety/state porte-t-il `permis_base` ?

`permis_base` n'existe que dans l'état publié par le nœud d'état de P2-01. Le voir suffit donc à
prouver que c'est bien lui qui tourne, et non l'arbitre historique — c'est exactement ce que la
série de la veille n'avait pas vérifié, et qui lui a fait mesurer un autre nœud que le sien.

Sortie 0 si prêt, 1 sinon. Utilisable en shell comme dans un `if`.
"""
import json

import rclpy
from rclpy.node import Node
from std_msgs.msg import String


def main() -> int:
    rclpy.init()
    noeud = Node("sonde_pret")
    vu = {"pret": False}

    def sur_etat(msg: String) -> None:
        try:
            vu["pret"] = json.loads(msg.data).get("permis_base") is not None
        except Exception:
            pass

    noeud.create_subscription(String, "/safety/state", sur_etat, 10)
    for _ in range(25):
        rclpy.spin_once(noeud, timeout_sec=0.2)
        if vu["pret"]:
            break
    noeud.destroy_node()
    rclpy.try_shutdown()
    return 0 if vu["pret"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
