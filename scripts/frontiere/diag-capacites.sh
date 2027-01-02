#!/bin/bash
# diag-capacites.sh — pourquoi la capacité `navigation` reste inactive ?
#
# Chaîne déclarée dans capabilities_sim.yaml : base (odom ≥ 8 Hz, cmd_vel_safe ≥ 18 Hz,
# action execute_skill) -> lidar (/scan ≥ 8 Hz) -> mapping (/map) -> navigation
# (/navigate_to_pose). On mesure chaque maillon, et on lit l'état publié par le gestionnaire.
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /ws/.nuit/i/setup.bash ] && source /ws/.nuit/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=/ws/tests/frontiere/diag-capacites
mkdir -p "$sortie"

timeout 900 ros2 launch clawbot_sim navigation.launch.py headless:=true monde:=piece.sdf \
    pose_initiale:=transport jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/nav.log" 2>&1 &
nav=$!
sleep 25
timeout 60 ros2 run clawbot_executive skill_server --ros-args \
    -p registre:=/ws/clawbot_executive/config/skills.yaml > "$sortie/skills.log" 2>&1 &
sleep 70

echo "--- etat des capacites"
timeout 20 ros2 topic echo --once /clawbot/capabilities/state 2>/dev/null | head -20 \
    > "$sortie/etat.txt"
cat "$sortie/etat.txt"

for sujet in /odom /scan /cmd_vel_safe /map; do
    echo -n "$sujet : "
    timeout 12 ros2 topic hz "$sujet" 2>&1 | grep -m1 "average rate" || echo "aucune mesure"
done
echo "--- actions"
timeout 20 ros2 action list 2>/dev/null | head -6

kill %2 2>/dev/null
kill -INT $nav 2>/dev/null
sleep 3
pkill -f "ign gazebo" 2>/dev/null
echo "=== diag-capacites termine ==="
