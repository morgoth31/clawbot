"""Lit une fois /arm/servo_angles et l'écrit en JSON : mesure des cinq axes du bras.

Sert aux rejeux B.9 et B.10 : comparer l'angle MESURÉ à l'angle DEMANDÉ, jamais « ça a bougé ».
"""
import json
import sys
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import Int32MultiArray


def main():
    rclpy.init()
    n = Node("lit_angles")
    recu = {}
    n.create_subscription(Int32MultiArray, "/arm/servo_angles",
                          lambda m: recu.update(angles=list(m.data)), 10)
    fin = time.time() + 10.0
    while time.time() < fin and not recu:
        rclpy.spin_once(n, timeout_sec=0.2)
    print(json.dumps(recu))
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
