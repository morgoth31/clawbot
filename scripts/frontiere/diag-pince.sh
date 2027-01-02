#!/bin/bash
# diag-pince.sh — l'échec du premier geste de `./clawbot pince`, avec l'état complet du garde.
# Séquence de la commande : lancement, attente de la chaîne, préparation du transport, puis
# le geste de dégagement, en enregistrant tous les /safety/state.
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

timeout 1500 ros2 launch clawbot_sim sim.launch.py monde:=pince.sdf headless:=true \
    autorite:=etat odometrie:=ekf jeton_operateur:=/tmp/clawbot_sim_jeton \
    > /tmp/diag-pince-sim.log 2>&1 &
sim=$!
for i in $(seq 1 40); do
    sleep 6
    python3 /ws/scripts/frontiere/pret.py >/dev/null 2>&1 && { echo "chaine prete apres $((i * 6)) s"; break; }
done
python3 /ws/scripts/frontiere/attente_bras.py 660
echo "--- preparation du transport (comme la commande pince)"
python3 clawbot_sim/scripts/preparer_transport_sim.py --armer-base 2>&1 | tail -2
echo "--- geste de degagement, etat complet"
python3 /ws/scripts/frontiere/pince_etat.py 2>&1 | head -24

kill -INT $sim 2>/dev/null
sleep 3
pkill -f "ign gazebo" 2>/dev/null
echo "=== fin ==="
