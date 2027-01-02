#!/bin/bash
# p508.sh — P5-08 : la prise est-elle confirmée ? Vingt essais, dix avec balle, dix à vide.
#
# On relève l'angle du servo 6 après la fermeture, après la levée, et 2 s plus tard. Aucun
# seuil n'est appliqué ici : les valeurs sont versées telles quelles, c'est toi qui décides.
#
# Usage (dans le conteneur, /ws monté) : bash scripts/frontiere/p508.sh [dossier]
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
if [ -f /tmp/i/setup.bash ]; then
    source /tmp/i/setup.bash >/dev/null 2>&1
elif [ -f /ws/.nuit/i/setup.bash ]; then
    source /ws/.nuit/i/setup.bash >/dev/null 2>&1
fi
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=${1:-/ws/tests/frontiere/p508}
mkdir -p "$sortie"

timeout 2700 ros2 launch clawbot_sim sim.launch.py backend:=sim headless:=true pose_initiale:=transport \
    monde:=pince.sdf jeton_operateur:=/tmp/clawbot_sim_jeton pose_initiale:=transport \
    autorite:=etat odometrie:=ekf > "$sortie/sim.log" 2>&1 &
sim=$!
for i in $(seq 1 40); do
    sleep 6
    python3 /ws/scripts/frontiere/pret.py >/dev/null 2>&1 && { echo "chaine prete apres $((i * 6)) s"; break; }
done
# Le gestionnaire de controleurs vit dans le processus de Gazebo : on l'attend vraiment.
if ! python3 /ws/scripts/frontiere/attente_bras.py 180 > "$sortie/attente.log" 2>&1; then
    tail -2 "$sortie/attente.log"
    echo "bras non pret : arret" >&2
    kill -INT $sim 2>/dev/null
    exit 1
fi
tail -1 "$sortie/attente.log"
python3 clawbot_sim/scripts/preparer_transport_sim.py --armer-base > "$sortie/preparation.json" 2>&1
prep=$?
tail -1 "$sortie/preparation.json"
if [ "$prep" -ne 0 ]; then
    echo "preparation en echec (code $prep) : arret, aucun essai lance" >&2
    kill -INT $sim 2>/dev/null; sleep 3; pkill -f "ign gazebo"; exit $prep
fi
tail -1 "$sortie/preparation.json"

violations_avant=$(grep -c "state tolerance violation" "$sortie/sim.log" || true)
echo "violations avant la serie : $violations_avant (attendu 0)"

python3 /ws/scripts/frontiere/p508_prise.py "$sortie" 2> "$sortie/p508.log"
echo "--- sortie de la sonde"
tail -8 "$sortie/p508.log"
echo "violations du bras : $(grep 'state tolerance violation' "$sortie/sim.log" | grep -c bras_controller || true) (attendu 0)"

kill -INT $sim 2>/dev/null
sleep 4
pkill -f "ign gazebo" 2>/dev/null
echo "=== P5-08 termine, mesures dans $sortie/p508.json ==="
