"""Nœud d'état et de permis — P2-01.

Il publie l'armement, l'état et le permis de mouvement, et **aucune vitesse** : l'autorité de
vitesse reste au réflexe S1 (`clawbot-reflexes`), conformément à la décision C04. C'est le
remplaçant, pour cette fonction, de `clawbot-safety-arbitrator`, qui cumulait les deux rôles et
se disputait `/cmd_vel_safe` avec le réflexe.

Il est construit avec `jeton_obligatoire=True` : sans fichier de jeton, tout armement est refusé.
"""
import sys

import rclpy
from rclpy.executors import ExternalShutdownException

from .arbitrator import Arbitrator


def main():
    rclpy.init(args=sys.argv[1:])
    node = Arbitrator(avec_sortie_vitesse=False, nom="safety_state")
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.on_shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    main()
