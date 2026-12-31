#!/usr/bin/env python3
"""Calibration de la base, robot sur cales, client seul editeur de /cmd_vel_safe.

Quatre consignes (0,05 ; 0,10 ; 0,15 et -0,10 m/s) de 3 s chacune, avec relevé du
déplacement /odom, de la vitesse /odom (sortie EKF) et de /odom_raw (twist du pilote,
donc signe des encodeurs). Le rapport mesuré/attendu donne le facteur de correction du
rayon de roue.

Provenance : jetson@192.168.1.47, ~/clawbot (4bed855), ROS_DOMAIN_ID=28.
"""
import statistics
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

DUREE = 3.0
CONSIGNES = (0.05, 0.10, 0.15, -0.10)


class Calib(Node):
    def __init__(self):
        super().__init__("calib_base")
        self.pub = self.create_publisher(Twist, "/cmd_vel_safe", 10)
        self.x = None
        self.v_odom = []
        self.v_raw = []
        self.create_subscription(Odometry, "/odom", self.cb_odom, 20)
        self.create_subscription(Odometry, "/odom_raw", self.cb_raw, 20)

    def cb_odom(self, m):
        self.x = m.pose.pose.position.x
        self.v_odom.append(m.twist.twist.linear.x)

    def cb_raw(self, m):
        self.v_raw.append(m.twist.twist.linear.x)

    def tourne(self, d):
        t = time.time()
        while time.time() - t < d:
            rclpy.spin_once(self, timeout_sec=0.02)

    def roule(self, vx, duree):
        m = Twist()
        m.linear.x = vx
        t = time.time()
        while time.time() - t < duree:
            self.pub.publish(m)
            rclpy.spin_once(self, timeout_sec=0.02)
        z = Twist()
        for _ in range(15):
            self.pub.publish(z)
            rclpy.spin_once(self, timeout_sec=0.02)


def main():
    rclpy.init()
    c = Calib()
    c.tourne(5.0)
    if c.x is None:
        print("ECHEC : aucun message sur /odom")
        return 1
    print(f"editeurs /cmd_vel_safe : {c.count_publishers('/cmd_vel_safe')} "
          f"(1 = client seul, 2 = arbitre encore actif)")
    print(f"position initiale : {c.x:.4f} m\n")
    print(f"{'consigne':>9} | {'delta odom':>10} | {'attendu':>8} | {'rapport':>8} | "
          f"{'v odom':>8} | {'v raw':>8}")
    for vx in CONSIGNES:
        c.v_odom.clear()
        c.v_raw.clear()
        x0 = c.x
        c.roule(vx, DUREE)
        c.tourne(1.2)
        d = c.x - x0
        attendu = vx * DUREE
        vo = statistics.mean(c.v_odom) if c.v_odom else 0.0
        vr = statistics.mean(c.v_raw) if c.v_raw else 0.0
        print(f"{vx:+9.2f} | {d:+10.4f} | {attendu:+8.3f} | "
              f"{(d / attendu * 100 if attendu else 0):+7.1f}% | "
              f"{vo:+8.4f} | {vr:+8.4f}")
    c.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
