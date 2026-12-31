#!/usr/bin/env python3
"""Minimum du cône frontal (±20°) tel que le calcule l'arbitre S1.

Le QoS capteur est obligatoire : un abonné fiable sur un `LaserScan` publié en best
 effort ne reçoit rien et le diagnostic conclut à tort à un capteur muet.

Usage : python3 sonde_cone.py [sujet]   (défaut /scan)
"""
import math
import sys

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan


class SondeCone(Node):
    def __init__(self, sujet: str, cone_deg: float):
        super().__init__("sonde_cone_frontal")
        self.cone = math.radians(cone_deg)
        self.create_subscription(LaserScan, sujet, self.cb, qos_profile_sensor_data)

    def cb(self, msg: LaserScan) -> None:
        vals = []
        for i, r in enumerate(msg.ranges):
            angle = msg.angle_min + msg.angle_increment * i
            if abs(angle) < self.cone and msg.range_min < r < msg.range_max:
                vals.append((math.degrees(angle), r))
        vals.sort(key=lambda item: item[1])
        if not vals:
            print("aucune mesure valide dans le cone")
        else:
            print(f"mesures={len(vals)} min={vals[:3]}")
        raise SystemExit(0)


def main() -> int:
    sujet = sys.argv[1] if len(sys.argv) > 1 else "/scan"
    rclpy.init()
    node = SondeCone(sujet, 20.0)
    try:
        rclpy.spin(node)
    except SystemExit:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
