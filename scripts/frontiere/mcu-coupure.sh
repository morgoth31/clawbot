#!/bin/bash
# mcu-coupure.sh — trois fois : trajet par le skill, S1 tue en route, base mesuree.
#
# Lancement `moteurs:=mcu` : le pont ecoute /sim/cmd_vel_moteurs, donc la consigne passe
# par `mcu_simule`, qui coupe les moteurs apres cmd_timeout_s sans consigne. Sans ce
# noeud, Gazebo garderait la derniere vitesse apres la mort de S1.
#
# Usage (dans le conteneur, /ws monte) : bash scripts/frontiere/mcu-coupure.sh [dossier]
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=${1:-/ws/tests/frontiere/mcu}
mkdir -p "$sortie"

code=0
for essai in 1 2 3; do
    # Un serveur PAR essai : le goal laisse en vol par la mort de S1 garde le bail, et le
    # suivant serait refuse en GOAL_LEASE_HELD (mesure du 2027-01-02, 10 h 35). Le fichier
    # de bail est propre a l'essai, pour la meme raison.
    # `ros2 run` ne tue pas le noeud qu'il lance : sans ce pkill, le serveur de l'essai
    # precedent survit avec son goal bloque et repond GOAL_LEASE_HELD (mesure du 10 h 39).
    pkill -f "[s]kill_server" 2>/dev/null
    sleep 1
    rm -f "/tmp/bail-$essai.json"
    ros2 run clawbot_executive skill_server --ros-args \
        -p registre:=/ws/clawbot_executive/config/skills.yaml \
        -p bail_state:="/tmp/bail-$essai.json" > "$sortie/skills-$essai.log" 2>&1 &
    sk=$!
    sleep 6
    echo "--- $(date +%H:%M:%S) essai $essai : lancement de la simulation (moteurs:=mcu)"
    timeout 600 ros2 launch clawbot_sim sim.launch.py monde:=piece.sdf headless:=true \
        odometrie:=ekf pose_initiale:=transport moteurs:=mcu \
        jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/sim-$essai.log" 2>&1 &
    sim=$!
    for i in $(seq 1 40); do
        sleep 3
        python3 /ws/clawbot_sim/scripts/attente_odom.py 5 /odom >/dev/null 2>&1 && break
    done
    sleep 15
    python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
        > "$sortie/preparation-$essai.json" 2>&1
    prep=$?
    if [ $prep -ne 0 ]; then
        echo "preparation en echec (code $prep) a l'essai $essai : $(tail -1 "$sortie/preparation-$essai.json")" >&2
        code=$prep
    else
        python3 /ws/scripts/frontiere/mcu_coupure.py "$sortie" 2> "$sortie/essai-$essai.log"
        [ $? -ne 0 ] && code=1
        cp -f "$sortie/mcu-coupure.json" "$sortie/mcu-coupure-$essai.json" 2>/dev/null
    fi
    kill $sk 2>/dev/null
    pkill -f "[s]kill_server" 2>/dev/null
    kill -INT $sim 2>/dev/null
    sleep 3
    pkill -f "[i]gn gazebo" 2>/dev/null
    sleep 2
done

echo "=== mcu-coupure termine (code $code) ==="
exit $code
