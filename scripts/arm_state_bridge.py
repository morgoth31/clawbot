#!/usr/bin/env python3
"""Publie les positions REELLES du bras sur /arm/joint_states, sans rien commander.

Le MCU de base publie l'angle courant des six servos sur `/arm/servo_angles`
(degres, entiers). Ce noeud les convertit en positions articulaires avec la meme
correspondance que le controleur de trajectoire (clawbot_arm_controller.servo_mapping)
et publie `/arm/joint_states` a 20 Hz.

Pourquoi il existe : `/joint_states` est alimente par le `joint_state_publisher`
generique, qui ne connait pas le materiel et publie donc des zeros. Dans RViz, le bras
apparait alors couche a l'horizontale alors qu'il est en pose de repos. Ce pont est en
LECTURE SEULE : il ne publie sur aucun topic de commande, on peut le lancer bras
immobile et sans personne a cote.

    ros2 run ? Non : script direct, apres avoir source l'espace de travail.
    source /home/jetson/clawbot-dev/install/setup.bash
    python3 /home/jetson/clawbot-dev/scripts/arm_state_bridge.py

Le pilote de base ne publie pas de couple ni de vitesse : `velocity` et `effort`
restent vides, ce qui est accepte par robot_state_publisher.
"""

import math

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import Int32MultiArray

from clawbot_arm_controller.servo_mapping import default_arm_specs, default_gripper_spec


class ArmStateBridge(Node):
    def __init__(self):
        super().__init__('arm_state_bridge')
        self.specs = default_arm_specs() + [default_gripper_spec()]
        self.names = [spec.joint for spec in self.specs]
        self.angles_deg = None

        self.create_subscription(Int32MultiArray, '/arm/servo_angles', self._on_servos, 10)
        self.pub = self.create_publisher(JointState, '/arm/joint_states', 10)
        self.timer = self.create_timer(0.05, self._publish)   # 20 Hz

        self.get_logger().info(
            'pont lecture seule actif : /arm/servo_angles -> /arm/joint_states '
            '(%d articulations)' % len(self.names))

    def _on_servos(self, msg):
        self.angles_deg = list(msg.data)

    def _publish(self):
        if self.angles_deg is None:
            return
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        for spec, angle in zip(self.specs, self.angles_deg):
            msg.name.append(spec.joint)
            msg.position.append(float(spec.to_joint_rad(float(angle))))
        self.pub.publish(msg)


def main():
    rclpy.init()
    node = ArmStateBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
