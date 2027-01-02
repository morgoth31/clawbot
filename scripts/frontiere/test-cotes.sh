#!/bin/bash
# test-cotes.sh — le partage station/robot, vérifié par les nœuds réellement lancés.
#
# Critère du plan (bloc 4) : « un test liste les nœuds des trois valeurs ; station + robot =
# tout, sans doublon ni oubli ». La table (clawbot_sim/cotes.py) est vérifiée par
# test_cotes.py ; ce script vérifie le LANCEMENT : ce que ros2 lance pour chaque valeur.
#
# Usage (dans le conteneur) : bash scripts/frontiere/test-cotes.sh
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /ws/.nuit/i/setup.bash ] && source /ws/.nuit/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=/ws/tests/frontiere/cotes
mkdir -p "$sortie"

lister() {
    local cote=$1 domaine=$2
    ROS_DOMAIN_ID=$domaine timeout 200 ros2 launch clawbot_sim sim.launch.py \
        monde:=vide.sdf headless:=true cote:=$cote autorite:=etat \
        jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/$cote.log" 2>&1 &
    local pid=$!
    sleep 45
    ROS_DOMAIN_ID=$domaine timeout 20 ros2 node list 2>/dev/null | sed 's#^/##' | sort -u \
        > "$sortie/$cote.noeuds.txt"
    kill -INT $pid 2>/dev/null
    sleep 3
    pkill -f "ign gazebo" 2>/dev/null
    echo "$cote : $(wc -l < "$sortie/$cote.noeuds.txt") noeuds"
}

lister station 41
lister robot 42
lister tout 43

python3 - "$sortie" <<'PY'
import sys, pathlib
d = pathlib.Path(sys.argv[1])
lire = lambda n: set((d / f"{n}.noeuds.txt").read_text().split())
station, robot, tout = lire("station"), lire("robot"), lire("tout")
print(f"station {len(station)} | robot {len(robot)} | tout {len(tout)}")
print("communs station/robot :", sorted(station & robot) or "aucun")
print("dans tout, absents de station+robot :", sorted(tout - station - robot) or "aucun")
print("dans station+robot, absents de tout :", sorted((station | robot) - tout) or "aucun")
PY
echo "=== test-cotes termine : $sortie ==="
