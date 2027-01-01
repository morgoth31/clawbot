#!/bin/bash
# serie-frontiere.sh — cinq essais NEUFS de la frontière commune, un Gazebo par essai.
#
# La préparation met le bras en transport SANS armer : la phase « désarmé » est mesurée avant
# l'armement, ce qui n'était pas le cas de la série précédente.
#
# Usage (dans le conteneur, /ws monté) : bash tests/frontiere/serie-frontiere.sh
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
source /ws/install/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
base=/ws/tests/frontiere
sortie=${1:-/ws/tests/frontiere/resultats}
mkdir -p "$sortie"

for n in 1 2 3 4 5; do
    d=$sortie/essai-$n
    mkdir -p "$d"
    echo "########## essai $n ##########"
    timeout 300 ros2 launch clawbot_sim sim.launch.py backend:=sim headless:=true \
        monde:=piece.sdf jeton_operateur:=/tmp/clawbot_sim_jeton pose_initiale:=transport \
        autorite:=etat odometrie:=ekf > "$d/sim.log" 2>&1 &
    sim=$!
    for i in $(seq 1 20); do
        sleep 6
        if python3 /ws/scripts/frontiere/pret.py; then echo "chaine prete apres $((i * 6)) s"; break; fi
    done
    sleep 3
    # Pas de --armer-base : la base reste désarmée pour la phase A.
    python3 clawbot_sim/scripts/preparer_transport_sim.py > "$d/preparation.json" 2>&1
    tail -1 "$d/preparation.json"
    sleep 2

    timeout 240 python3 /ws/scripts/frontiere/essai_frontiere.py "$d" > "$d/essai.log" 2>&1
    tail -1 "$d/essai.log"

    kill -INT $sim 2>/dev/null
    sleep 4
    pkill -f "ign gazebo" 2>/dev/null
    sleep 4
done
echo "########## serie frontiere terminee ##########"
