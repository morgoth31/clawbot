#!/usr/bin/env python3
"""Amène le bras en pose de transport, un axe à la fois, par pas de 15 degrés.

Chaque pas vérifie que l'axe suit la consigne : si la position mesurée ne suit pas,
l'axe est déclaré bloqué et la séquence s'arrête sans insister.

Cible = pose de transport documentée [90, 180, 0, 0, 90] et pince 149.
Ordre : pince, poignet, coude, épaule, base du bras — l'épaule en dernier.
Provenance : /home/jetson/clawbot (4bed855), ROS_DOMAIN_ID=28, /servo_ctrl et /arm/servo_angles.
"""
import time
import rclpy
from rclpy.node import Node
from std_msgs.msg import Int32MultiArray

CIBLE = {1: 90, 2: 180, 3: 0, 4: 0, 5: 90, 6: 149}
ORDRE = [6, 5, 4, 3, 2, 1]
PAS = 15
TOLERANCE = 8


class Bras(Node):
    def __init__(self):
        super().__init__("pose_transport")
        self.pub = self.create_publisher(Int32MultiArray, "/servo_ctrl", 10)
        self.dernier = None
        self.create_subscription(Int32MultiArray, "/arm/servo_angles", self.cb, 10)

    def cb(self, msg):
        self.dernier = list(msg.data)

    def attendre_abonne(self, limite=15.0):
        fin = time.time() + limite
        while time.time() < fin:
            rclpy.spin_once(self, timeout_sec=0.1)
            if self.count_subscribers("/servo_ctrl") > 0 and self.dernier is not None:
                return True
        return False

    def lire(self, attente=2.0):
        fin = time.time() + attente
        while time.time() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
        return list(self.dernier) if self.dernier else None

    def envoyer(self, sid, angle):
        m = Int32MultiArray()
        m.data = [int(sid), int(angle)]
        for _ in range(3):                 # trois envois : un seul peut se perdre à l'appairage
            self.pub.publish(m)
            time.sleep(0.25)


def main():
    rclpy.init()
    b = Bras()
    if not b.attendre_abonne():
        print("ECHEC : /servo_ctrl sans abonné ou aucune lecture d'angle")
        return 1
    etat = b.lire(2.0)
    print(f"depart : {etat}")

    for sid in ORDRE:
        depart = etat[sid - 1]
        cible = CIBLE[sid]
        if depart < 0:
            print(f"servo {sid}: illisible ({depart}), ignoré")
            continue
        sens = 1 if cible > depart else -1
        while depart != cible:
            suivant = depart + sens * min(PAS, abs(cible - depart))
            b.envoyer(sid, suivant)
            mesure = b.lire(2.0)
            if mesure is None:
                print(f"servo {sid}: plus aucune lecture, arrêt")
                return 1
            reel = mesure[sid - 1]
            if abs(reel - suivant) > TOLERANCE:
                print(f"servo {sid}: consigne {suivant}, mesuré {reel} "
                      f"-> BLOQUÉ, séquence arrêtée")
                etat = mesure
                print(f"etat final : {etat}")
                return 2
            print(f"servo {sid}: {depart} -> {reel}")
            depart = reel
            etat = mesure

    final = b.lire(2.0)
    print(f"\netat final : {final}")
    attendu = [CIBLE[i] for i in range(1, 7)]
    ecarts = [f - a for f, a in zip(final, attendu)]
    print(f"attendu    : {attendu}")
    print(f"ecarts     : {ecarts}")
    enveloppe = 175 <= final[1] <= 185
    print(f"servo 2 dans [175, 185] : {enveloppe}")
    b.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
