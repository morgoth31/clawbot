#!/bin/bash
# nav-s1.sh — navigate_to PAR S1, par l'action /clawbot/execute_skill.
#
# Dix buts, trois annulations, trois arrêts d'urgence, un but hors de la pièce.
# La pose de référence est celle de GAZEBO, comparée au but DEMANDÉ.
#
# Le gestionnaire de capacités est celui de sim.launch.py : en simulation la capacité
# `navigation` n'est pas gérée par le service (mesure du 2027-01-02 :
# CAPABILITY_NOT_MANAGED, « lancer/arreter via le launch SIM ») ; elle est déclarée
# `ready_when: /navigate_to_pose`. On attend donc cette action, pas un service.
#
# Usage (dans le conteneur, /ws monté) : bash scripts/frontiere/nav-s1.sh [dossier]
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
[ -f /ws/.nuit/i/setup.bash ] && source /ws/.nuit/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=${1:-/ws/tests/frontiere/nav-s1}
mkdir -p "$sortie"

timeout 3000 ros2 launch clawbot_sim navigation.launch.py headless:=true monde:=piece.sdf \
    pose_initiale:=transport jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/nav.log" 2>&1 &
nav=$!

echo "--- attente de /odom"
for i in $(seq 1 60); do
    sleep 5
    python3 /ws/clawbot_sim/scripts/attente_odom.py 10 /odom >/dev/null 2>&1 && \
        { echo "base prete apres $((i * 5)) s"; break; }
done

echo "--- attente de l'action /navigate_to_pose"
pret=non
for i in $(seq 1 60); do
    sleep 5
    if ros2 action list 2>/dev/null | grep -q "^/navigate_to_pose$"; then
        pret=oui; echo "action presente apres $((i * 5)) s"; break
    fi
done
if [ "$pret" != oui ]; then
    echo "action /navigate_to_pose absente : arret" >&2
    kill -INT $nav 2>/dev/null; sleep 3; pkill -f "ign gazebo" 2>/dev/null
    exit 1
fi
# Nav2 démarre vingt secondes après SLAM ; on laisse la bascule des cycles se faire.
sleep 25

echo "--- serveur de skills"
timeout 2400 ros2 run clawbot_executive skill_server --ros-args \
    -p registre:=/ws/clawbot_executive/config/skills.yaml > "$sortie/skills.log" 2>&1 &
sk=$!
sleep 8

echo "--- armement de la base (S1 juge /cmd_vel/nav)"
python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
    > "$sortie/preparation.json" 2>&1
prep=$?
tail -1 "$sortie/preparation.json"
if [ "$prep" -ne 0 ]; then
    echo "preparation en echec (code $prep) : arret, aucun but envoye" >&2
    kill $sk 2>/dev/null
    kill -INT $nav 2>/dev/null
    sleep 3
    pkill -f "ign gazebo" 2>/dev/null
    exit $prep
fi

python3 /ws/scripts/frontiere/nav_s1.py "$sortie" 2> "$sortie/nav_s1.log"
code=$?
echo "--- sortie de la sonde"
tail -14 "$sortie/nav_s1.log"

kill $sk 2>/dev/null
kill -INT $nav 2>/dev/null
sleep 4
pkill -f "ign gazebo" 2>/dev/null
echo "=== nav-s1 termine (code $code), mesures dans $sortie/nav_s1.json ==="
exit $code
