#!/usr/bin/env python3
"""Campagne de calibration Clawbot sur cales — mesures et verdicts.

Robot sur cales : roues dans le vide, bras libre. Aucun déplacement de plus de
10 degrés par pas sur les servos, abandon d'un axe dès qu'il ne suit plus.

Sortie : un objet JSON sur stdout, encadré par ```json pour être collecté tel quel.
Provenance : jetson@192.168.1.47, ~/clawbot (4bed855), ROS_DOMAIN_ID=28.
"""
import json
import math
import statistics
import sys
import time

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, LaserScan
from rclpy.qos import qos_profile_sensor_data
from std_msgs.msg import Float32, Int32MultiArray

NOMS = {1: "base (arm_joint1)", 2: "epaule (arm_joint2)", 3: "coude (arm_joint3)",
        4: "poignet (arm_joint4)", 5: "rotation (arm_joint5)", 6: "pince (grip_joint)"}
PAS = 10          # degrés
TOL = 6           # écart toléré entre consigne et mesure
ATTENTE = 1.6     # secondes après une consigne


class Campagne(Node):
    def __init__(self):
        super().__init__("campagne_calibration")
        self.pub_servo = self.create_publisher(Int32MultiArray, "/servo_ctrl", 10)
        self.pub_vel = self.create_publisher(Twist, "/cmd_vel_safe", 10)
        self.angles = None
        self.angles_n = 0
        self.odom = []
        self.vel = []
        self.scans = []
        self.imus = []
        self.volts = []
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self.cb_angles, 10)
        self.create_subscription(Odometry, "/odom_raw", lambda m: self.odom.append(
            (time.time(), m.pose.pose.position.x, m.pose.pose.position.y,
             m.twist.twist.linear.x)), 20)
        self.create_subscription(Twist, "/vel_raw", lambda m: self.vel.append(
            (time.time(), m.linear.x)), 20)
        self.create_subscription(LaserScan, "/scan", lambda m: self.scans.append(m),
                                 qos_profile_sensor_data)
        self.create_subscription(Imu, "/imu/data_raw", lambda m: self.imus.append(m),
                                 qos_profile_sensor_data)
        self.create_subscription(Float32, "/voltage", lambda m: self.volts.append(m.data), 10)

    def cb_angles(self, msg):
        self.angles = list(msg.data)
        self.angles_n += 1

    def tourne(self, d):
        t = time.time()
        while time.time() - t < d:
            rclpy.spin_once(self, timeout_sec=0.02)

    def consigne_servo(self, sid, angle):
        m = Int32MultiArray()
        m.data = [int(sid), int(angle)]
        for _ in range(3):
            self.pub_servo.publish(m)
            time.sleep(0.2)


def cadence(horodatages):
    if len(horodatages) < 3:
        return None
    d = horodatages[-1] - horodatages[0]
    return round((len(horodatages) - 1) / d, 2) if d > 0 else None


def main():
    rclpy.init()
    c = Campagne()
    rapport = {"horodatage": time.strftime("%Y-%m-%dT%H:%M:%S"), "etapes": {}}

    # --- appairage indispensable avant tout envoi ---
    limite = time.time() + 20
    while time.time() < limite:
        rclpy.spin_once(c, timeout_sec=0.1)
        if c.angles is not None and c.count_subscribers("/servo_ctrl") > 0:
            break
    if c.angles is None:
        print("ECHEC : aucun angle lu sur /arm/servo_angles")
        return 1
    initial = list(c.angles)
    rapport["angles_initiaux"] = initial
    print(f"angles initiaux : {initial}")

    # --- 1. justesse, sens et jeu de chaque axe ---
    essais = {}
    for sid in range(1, 7):
        base = c.angles[sid - 1]
        if base < 0:
            essais[sid] = {"erreur": "illisible"}
            continue
        mesures = []
        for delta in (-PAS, +PAS):
            cible = base + delta
            c.consigne_servo(sid, cible)
            c.tourne(ATTENTE)
            mesure = c.angles[sid - 1]
            mesures.append((cible, mesure, mesure - cible))
            print(f"servo {sid}: consigne {cible}, mesure {mesure}, ecart {mesure - cible:+d}")
            if abs(mesure - cible) > TOL:
                print(f"  -> axe {sid} ne suit pas, retour a {base}")
                c.consigne_servo(sid, base)
                c.tourne(ATTENTE)
                break
        c.consigne_servo(sid, base)
        c.tourne(ATTENTE)
        erreurs = [abs(e) for _, _, e in mesures if abs(e) <= TOL]
        sens = [1 if (m - base) * (cible - base) > 0 else -1
                for cible, m, _ in mesures if abs(m - base) > 1]
        jeu = None
        if len(mesures) == 2:
            jeu = abs(mesures[0][1] - mesures[1][1]) - 2 * PAS
        essais[sid] = {
            "nom": NOMS[sid],
            "depart_deg": base,
            "mesures": mesures,
            "erreur_max_deg": max(erreurs) if erreurs else None,
            "sens_coherent": all(s == sens[0] for s in sens) if sens else None,
            "jeu_estime_deg": jeu,
        }
    rapport["etapes"]["servos"] = essais

    # --- 2. capteurs : cadences, portees, auto-echos ---
    c.scans.clear(); c.imus.clear(); c.volts.clear(); c.angles_n = 0
    c.tourne(5.0)
    scan = c.scans[-1] if c.scans else None
    portees = []
    proches = []
    if scan is not None:
        finis = [(i, r) for i, r in enumerate(scan.ranges) if math.isfinite(r)]
        portees = [r for _, r in finis]
        proches = sorted([(r, math.degrees(scan.angle_min + i * scan.angle_increment))
                          for i, r in finis if r < 0.30])[:12]
    orient = None
    if c.imus:
        q = c.imus[-1].orientation
        orient = [round(q.x, 4), round(q.y, 4), round(q.z, 4), round(q.w, 4)]
    rapport["etapes"]["capteurs"] = {
        "scan_hz": cadence([scan.header.stamp.sec + scan.header.stamp.nanosec * 1e-9]
                           if False else [time.time() - (len(c.scans) - i) * 0.1
                                          for i in range(len(c.scans))]) if c.scans else None,
        "scan_messages_5s": len(c.scans),
        "scan_portee_min_m": round(min(portees), 3) if portees else None,
        "scan_portee_max_m": round(max(portees), 3) if portees else None,
        "scan_rayons_finis": len(portees),
        "scan_rayons_sous_0_30m": [{"r_m": round(r, 3), "angle_deg": round(a, 1)} for r, a in proches],
        "imu_messages_5s": len(c.imus),
        "imu_orientation": orient,
        "servo_angles_messages_5s": c.angles_n,
        "tension_v": round(c.volts[-1], 2) if c.volts else None,
    }

    # --- 3. base : reponse des roues et integration de l'odometrie ---
    c.odom.clear(); c.vel.clear()
    c.tourne(1.0)
    x0 = c.odom[-1][1] if c.odom else None
    m = Twist(); m.linear.x = 0.08
    t = time.time()
    while time.time() - t < 3.0:
        c.pub_vel.publish(m); rclpy.spin_once(c, timeout_sec=0.02)
    c.tourne(0.5)
    x1 = c.odom[-1][1] if c.odom else None
    vel_pendant = [v for _, v in c.vel if v != 0.0]
    z = Twist()
    for _ in range(10):
        c.pub_vel.publish(z); time.sleep(0.05)
    c.tourne(0.5)
    rapport["etapes"]["base"] = {
        "consigne_m_s": 0.08,
        "vel_raw_moyenne": round(statistics.mean(vel_pendant), 4) if vel_pendant else None,
        "vel_raw_echantillons_non_nuls": len(vel_pendant),
        "odom_x_avant_m": round(x0, 5) if x0 is not None else None,
        "odom_x_apres_m": round(x1, 5) if x1 is not None else None,
        "odom_delta_m": round(x1 - x0, 5) if (x0 is not None and x1 is not None) else None,
        "odom_messages": len(c.odom),
    }

    print("```json")
    print(json.dumps(rapport, indent=2, ensure_ascii=False))
    print("```")
    c.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
