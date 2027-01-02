"""Attend que la chaîne du bras soit réellement prête, en interrogeant le gestionnaire.

Deux conditions, mesurées à la source :

1. `bras_controller` et `pince_controller` sont **active** — demandé au gestionnaire par le
   service `ListControllers`, et non par la ligne de commande `ros2` lancée en sous-processus
   (mesuré : dans la boucle elle rendait une liste vide alors que les contrôleurs étaient
   actifs, la même commande tapée à la main les affichait) ;
2. `/arm/servo_angles` publie ses six angles — c'est la chaîne complète qui a parlé.

Attendre `/odom` ne suffit pas : Gazebo publie l'odométrie avant que le gestionnaire de
contrôleurs n'existe, et un but envoyé à ce moment est refusé — « Can't accept new action
goals. Controller is not running. »

Sortie : 0 si prêt, 1 sinon. Aucune écriture.
"""
import sys
import time

import rclpy
from controller_manager_msgs.srv import ListControllers
from rclpy.node import Node
from std_msgs.msg import Int32MultiArray

ATTENDUS = ("bras_controller", "pince_controller")


class Attente(Node):
    def __init__(self):
        super().__init__("attente_bras")
        self.angles = None
        self.client = self.create_client(ListControllers, "/controller_manager/list_controllers")
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self._sur_angles, 10)

    def _sur_angles(self, m):
        self.angles = list(m.data)

    def controleurs(self) -> dict:
        """{nom: état} des deux contrôleurs attendus, {} si le service ne répond pas."""
        if not self.client.service_is_ready():
            return {}
        futur = self.client.call_async(ListControllers.Request())
        fin = time.time() + 10.0
        while time.time() < fin and not futur.done():
            rclpy.spin_once(self, timeout_sec=0.2)
        if not futur.done() or futur.result() is None:
            return {}
        return {c.name: c.state for c in futur.result().controller if c.name in ATTENDUS}


def main() -> int:
    # Le gestionnaire de contrôleurs vit dans le processus de Gazebo : en rendu logiciel il
    # lui faut plusieurs minutes pour apparaître (mesure : actif à ~4,5 min).
    delai = float(sys.argv[1]) if len(sys.argv) > 1 else 660.0
    rclpy.init()
    n = Attente()
    fin = time.time() + delai
    etats = {}
    while time.time() < fin:
        rclpy.spin_once(n, timeout_sec=1.0)
        etats = n.controleurs()
        if len(etats) == 2 and all(v == "active" for v in etats.values()) \
                and len(n.angles or []) == 6:
            print(f"bras pret : {etats} | angles {n.angles}", flush=True)
            n.destroy_node()
            rclpy.try_shutdown()
            return 0
    print(f"bras non pret apres {delai:.0f} s : controleurs {etats} | angles {n.angles} | "
          f"service {'disponible' if n.client.service_is_ready() else 'absent'}", flush=True)
    n.destroy_node()
    rclpy.try_shutdown()
    return 1


if __name__ == "__main__":
    sys.exit(main())
