#!/bin/bash
# mesure-demarrage.sh — étape 1 : que devient la simulation pendant le chargement des
# contrôleurs ? Même lancement que ./clawbot pince, et on relève chaque seconde le RTF
# (/clock contre temps réel) et l'âge de odom, scan, imu, voltage, arm. Rien n'est corrigé.
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=/ws/tests/frontiere/mesure-demarrage
mkdir -p "$sortie"

timeout 900 ros2 launch clawbot_sim sim.launch.py monde:=pince.sdf headless:=true \
    autorite:=etat odometrie:=ekf pose_initiale:=transport \
    jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/sim.log" 2>&1 &
sim=$!

python3 /ws/scripts/frontiere/mesure_demarrage.py "$sortie" 300 2> "$sortie/sonde.log"

kill -INT $sim 2>/dev/null
sleep 4
pkill -f "ign gazebo" 2>/dev/null
echo "=== mesure terminee : $sortie/mesure_demarrage.json ==="
