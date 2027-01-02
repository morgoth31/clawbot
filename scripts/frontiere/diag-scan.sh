#!/bin/bash
# diag-scan.sh — où s'arrête le lidar ? Gazebo -> pont (/scan_brut) -> scan_cadre (/scan).
#
# Une seule question : le capteur publie-t-il, et le pont transmet-il ? On regarde les trois
# étages, sans rien corriger.
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /ws/.nuit/i/setup.bash ] && source /ws/.nuit/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=/ws/tests/frontiere/diag-scan
mkdir -p "$sortie"

timeout 600 ros2 launch clawbot_sim sim.launch.py monde:=pince.sdf headless:=true \
    autorite:=etat odometrie:=ekf pose_initiale:=transport \
    jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/sim.log" 2>&1 &
sim=$!
sleep 60

echo "--- sujets Gazebo qui parlent du lidar"
timeout 20 ign topic -l 2>/dev/null | grep -i lidar | head -5
echo "--- frequence du sujet Gazebo /lidar (5 s)"
timeout 12 ign topic -e -t /lidar -n 1 >/dev/null 2>&1 && echo "un message /lidar recu" || echo "AUCUN message /lidar"
echo "--- sujets ROS"
timeout 20 ros2 topic list 2>/dev/null | grep -E "scan|lidar" | head -5
echo "--- hz /scan_brut (8 s)"
timeout 10 ros2 topic hz /scan_brut 2>&1 | head -3
echo "--- hz /scan (8 s)"
timeout 10 ros2 topic hz /scan 2>&1 | head -3
echo "--- scan_cadre vivant ?"
timeout 20 ros2 node list 2>/dev/null | grep -E "scan_cadre" || echo "scan_cadre ABSENT"
echo "--- erreurs du lancement"
grep -iE "scan|lidar|error" "$sortie/sim.log" | tail -8

kill -INT $sim 2>/dev/null
sleep 3
pkill -f "ign gazebo" 2>/dev/null
echo "=== diag-scan termine ==="
