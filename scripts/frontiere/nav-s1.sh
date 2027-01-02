#!/bin/bash
# nav-s1.sh — navigate_to PAR S1, par l'action /clawbot/execute_skill.
#
# Dix buts atteints, trois annulations, trois arrêts d'urgence, un but hors de la pièce.
# La pose de référence est celle de GAZEBO, comparée au but DEMANDÉ — jamais à ce que le
# skill prétend avoir fait.
#
# Usage (dans le conteneur, /ws monté) : bash scripts/frontiere/nav-s1.sh [dossier]
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=${1:-/ws/tests/frontiere/nav-s1}
mkdir -p "$sortie"

timeout 3000 ros2 launch clawbot_sim navigation.launch.py headless:=true monde:=piece.sdf \
    jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/nav.log" 2>&1 &
nav=$!
for i in $(seq 1 40); do
    sleep 6
    python3 /ws/clawbot_sim/scripts/attente_odom.py 20 /odom >/dev/null 2>&1 && \
        { echo "base prete apres $((i * 6)) s"; break; }
done
# SLAM doit avoir publié map -> odom, et Nav2 s'être activé : sans les deux, le but est
# refusé et l'échec ressemble à un problème de navigation.
sleep 20

echo "--- gestionnaire de capacites (backend faux, manifeste de simulation)"
ros2 run clawbot_capabilities gestionnaire --ros-args \
    -p manifest_path:=/ws/clawbot_capabilities/config/capabilities_sim.yaml \
    -p backend:=faux > "$sortie/capacites.log" 2>&1 &
cap=$!
sleep 6
ros2 service call /clawbot/capabilities/set clawbot_interfaces/srv/SetCapability \
    "{name: navigation, active: true}" > "$sortie/capacite-navigation.log" 2>&1
tail -2 "$sortie/capacite-navigation.log"

echo "--- serveur de skills"
timeout 2400 ros2 run clawbot_executive skill_server --ros-args \
    -p registre:=/ws/clawbot_executive/config/skills.yaml > "$sortie/skills.log" 2>&1 &
sk=$!
sleep 8

echo "--- armement de la base (S1 juge /cmd_vel/nav)"
python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base 2>&1 | tail -1

python3 /ws/scripts/frontiere/nav_s1.py "$sortie" 2> "$sortie/nav_s1.log"
code=$?
echo "--- sortie de la sonde"
tail -12 "$sortie/nav_s1.log"

kill $sk $cap 2>/dev/null
kill -INT $nav 2>/dev/null
sleep 4
pkill -f "ign gazebo" 2>/dev/null
echo "=== nav-s1 termine (code $code), mesures dans $sortie/nav_s1.json ==="
exit $code
