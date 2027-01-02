#!/bin/bash
# demarrages.sh — trois démarrages, trois bras armés (critère du bloc 1).
#
# Chaque essai : lancement + attente des trois contrôleurs avec hold tenu 3 s + préparation
# du transport (PBIT et armement de la base). On ne lance PAS le scénario : le critère porte
# sur le démarrage. Le résultat de chaque essai est écrit tel quel.
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
[ -f /ws/.nuit/i/setup.bash ] && source /ws/.nuit/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=/ws/tests/frontiere/demarrages
mkdir -p "$sortie"
: > "$sortie/essais.txt"

essai() {
    local n=$1
    timeout 600 ros2 launch clawbot_sim sim.launch.py monde:=pince.sdf headless:=true \
        autorite:=etat odometrie:=ekf pose_initiale:=transport \
        jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/sim-$n.log" 2>&1 &
    local pid=$!
    sleep 25
    if ! timeout 200 python3 /ws/scripts/frontiere/attente_bras.py 180 > "$sortie/attente-$n.log" 2>&1; then
        echo "essai $n : bras NON pret — $(tail -1 "$sortie/attente-$n.log")" >> "$sortie/essais.txt"
        kill -INT $pid 2>/dev/null; sleep 3; pkill -f "ign gazebo"; return 1
    fi
    timeout 200 python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
        > "$sortie/preparation-$n.json" 2>&1
    local code=$?
    local arme
    arme=$(grep -o '"base_armee": [a-z]*' "$sortie/preparation-$n.json" | head -1)
    echo "essai $n : attente=$(tail -1 "$sortie/attente-$n.log") | preparation code=$code | $arme" \
        >> "$sortie/essais.txt"
    kill -INT $pid 2>/dev/null
    sleep 4
    pkill -f "ign gazebo" 2>/dev/null
    sleep 3
    [ "$code" -eq 0 ]
}

for n in 1 2 3; do
    essai "$n" && echo "essai $n : OK" || echo "essai $n : ECHEC"
done
echo "=== demarrages termines ==="
cat "$sortie/essais.txt"
