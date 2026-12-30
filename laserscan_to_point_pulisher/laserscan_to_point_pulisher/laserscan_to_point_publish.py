#!/usr/bin/env python3
# Copyright 2026 Clawbot
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Path
from sensor_msgs.msg import LaserScan
import math
from rclpy.qos import QoSProfile, ReliabilityPolicy


class laserscanToPointPublish(Node):

    def __init__(self):
        super().__init__('robot_pose_publisher')
        self.qos_profile = QoSProfile(depth=1)
        self.qos_profile.reliability = ReliabilityPolicy.BEST_EFFORT
        self.subscription = self.create_subscription(
            LaserScan, "/scan", self.laserscan_callback, self.qos_profile)
        # self.subscription = self.create_subscription(
        #     LaserScan,
        #     '/scan',
        #     self.laserscan_callback,
        #     10)
        self.sacn_point_publisher = self.create_publisher(
            Path,
            '/scan_points',
            10)

    def laserscan_callback(self, msg):
        #            print(msg)
        angle_increment = msg.angle_increment
        laserscan = msg.ranges
#            print(laserscan)
        laser_points = self.laserscan_to_points(laserscan, angle_increment, angle_increment)
        self.sacn_point_publisher.publish(laser_points)

    def laserscan_to_points(self, laserscan, angle_min, angle_increment):
        points = []
        angle = angle_min
        laser_points = Path()

        for distance in laserscan:
            x = distance * math.cos(angle)
            y = distance * math.sin(angle)
            pose = PoseStamped()
            pose.pose.position.x = x
            pose.pose.position.y = y
            points.append(pose)
            angle += angle_increment
        laser_points.poses = points

        return laser_points


def main(args=None):
    rclpy.init(args=args)

    robot_laser_scan_publisher = laserscanToPointPublish()

    rclpy.spin(robot_laser_scan_publisher)

    robot_laser_scan_publisher.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
