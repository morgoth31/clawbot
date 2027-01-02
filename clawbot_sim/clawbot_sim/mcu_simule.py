"""Carte moteurs simulée : la coupure de sécurité du vrai pilote, côté station (HIL).

Le pilote réel (`base_driver.py`) coupe les moteurs après `cmd_timeout_s` sans consigne —
0,3 s dans la configuration du robot. La simulation ne l'a pas : en HIL, si le câble tombe,
la base simulée continuerait sur la dernière vitesse reçue.

Ce nœud tient cette place, et rien d'autre :

  /cmd_vel_safe  ->  mcu_simule  ->  /sim/cmd_vel_moteurs  ->  pont Gazebo

Trois règles :

  - le délai est LU dans la configuration du robot (`cmd_timeout_s`), jamais recopié :
    une valeur écrite en dur ici divergerait au premier réglage ;
  - il se compte en TEMPS RÉEL (`time.monotonic`), pas en temps simulé : une coupure de
    câble ne fait pas avancer `/clock`, et un délai simulé ne s'écoulerait jamais ;
  - `/cmd_vel_safe` garde S1 comme seul éditeur : ce nœud n'écoute que là et ne publie
    que sur `/sim/cmd_vel_moteurs`.

Aucune écriture disque, aucun service.
"""
from __future__ import annotations

import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy

#: Délai de coupure si le paramètre est absent du lancement. Identique au défaut du pilote
#: (`base_driver.py`), pour que les deux chemins se comportent pareil sans configuration.
DELAI_PAR_DEFAUT_S = 0.3
#: Période de surveillance : quatre fois plus fine que le délai, pour ne pas le dépasser
#: de plus de 25 %.
PERIODE_SURVEILLANCE_S = 0.05


class McuSimule(Node):
    def __init__(self) -> None:
        super().__init__("mcu_simule")
        self.declare_parameter("cmd_timeout_s", DELAI_PAR_DEFAUT_S)
        self.delai_s = float(self.get_parameter("cmd_timeout_s").value)
        self.pub = self.create_publisher(Twist, "/sim/cmd_vel_moteurs", 10)
        # S1 est l'éditeur de /cmd_vel_safe ; on s'y abonne en RELIABLE, comme lui.
        qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(Twist, "/cmd_vel_safe", self._sur_consigne, qos)
        self.derniere = None          # instant monotone de la dernière consigne
        self.coupee = True            # au démarrage, les moteurs sont coupés
        self.create_timer(PERIODE_SURVEILLANCE_S, self._surveiller)
        self.get_logger().info(
            f"mcu_simule : coupure apres {self.delai_s:.3f} s sans consigne "
            f"(temps reel, /cmd_vel_safe -> /sim/cmd_vel_moteurs)")

    def _sur_consigne(self, msg: Twist) -> None:
        self.derniere = time.monotonic()
        self.coupee = False
        self.pub.publish(msg)

    def _surveiller(self) -> None:
        """Transmet zéro dès que le délai est dépassé — une seule fois par coupure."""
        if self.derniere is None or self.coupee:
            return
        if time.monotonic() - self.derniere > self.delai_s:
            self.pub.publish(Twist())
            self.coupee = True
            self.get_logger().warning(
                f"aucune consigne depuis {self.delai_s:.3f} s : moteurs simules coupes")


def main() -> int:
    rclpy.init()
    noeud = McuSimule()
    try:
        rclpy.spin(noeud)
    except KeyboardInterrupt:
        pass
    finally:
        noeud.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
