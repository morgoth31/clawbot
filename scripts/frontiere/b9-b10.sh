#!/bin/bash
# b9-b10.sh — rejeu de B.9 (pince), B.10 (MoveIt) et P5-04 (saisie) PAR LA CHAÎNE GARDÉE.
#
# Ce qui change par rapport aux rejeux d'origine : MoveIt et le scénario de saisie parlent à
# `arm_controller` et `grip_controller`, donc à `arm_trajectory_server` puis à `arm_guard`.
# La mise en pose initiale reste directe (exception documentée).
#
# Usage (dans le conteneur, /ws monté) : bash scripts/frontiere/b9-b10.sh
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
source /ws/install/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=/ws/tests/frontiere/b9-b10
mkdir -p "$sortie"

timeout 900 ros2 launch clawbot_sim sim.launch.py backend:=sim headless:=true \
    monde:=pince.sdf jeton_operateur:=/tmp/clawbot_sim_jeton pose_initiale:=transport \
    autorite:=etat odometrie:=ekf > "$sortie/sim.log" 2>&1 &
sim=$!
for i in $(seq 1 20); do
    sleep 6
    python3 /ws/scripts/frontiere/pret.py >/dev/null 2>&1 && { echo "chaine prete apres $((i * 6)) s"; break; }
done
sleep 3
python3 clawbot_sim/scripts/preparer_transport_sim.py --armer-base > "$sortie/preparation.json" 2>&1
tail -1 "$sortie/preparation.json"

# B.10 — MoveIt, quatre buts articulaires, exécution par arm_controller
echo "=== B.10 : move_group ==="
timeout 300 ros2 launch clawbot_moveit_config move_group_sim.launch.py urdf:=/tmp/clawbot_modele/modele.urdf execution:=true > "$sortie/movegroup.log" 2>&1 &
mg=$!
sleep 25
python3 /ws/scripts/frontiere/lit_angles.py > "$sortie/b10-angles-avant.json" 2>/dev/null
: > "$sortie/b10-but.jsonl"
i=0
for cible in "0.20,-0.10,0.10,0,0" "0.10,0.20,-0.10,0,0" "-0.15,0.10,0.20,0,0" "0.00,0.00,0.00,0,0"; do
    i=$((i + 1))
    echo "--- but $i : $cible"
    timeout 120 python3 /ws/scripts/moveit_plan.py --executer "$cible" > "$sortie/b10-but-$i.log" 2>&1
    tail -2 "$sortie/b10-but-$i.log"
    sleep 6
    angles=$(python3 /ws/scripts/frontiere/lit_angles.py 2>/dev/null)
    python3 -c "
import json
print(json.dumps({'but': $i, 'demande': '$cible', 'mesure': json.loads('''$angles''').get('angles')}))
" >> "$sortie/b10-but.jsonl"
done
kill $mg 2>/dev/null

# B.9 — la pince à trois poses. Ce n'est PAS la saisie : voir sonde_b9.py.
echo "=== B.9 : pince ==="
timeout 900 python3 /ws/scripts/frontiere/sonde_b9.py "$sortie/b9.json" > "$sortie/b9.log" 2>&1
tail -1 "$sortie/b9.log"
violations_b9=$(grep -c "state tolerance violation" "$sortie/sim.log" || true)

# P5-04 — saisie d'une balle de 4 cm, base déjà placée
echo "=== P5-04 : saisie ==="
timeout 1800 python3 clawbot_sim/scripts/scenario_pince.py > "$sortie/saisie.json" 2> "$sortie/saisie.log"
tail -1 "$sortie/saisie.log"

# Pendant la saisie, pince_controller en signale à chaque serrage : la balle le bloque, c'est
# l'effet voulu. Celles de bras_controller, et toutes celles d'avant la saisie, doivent valoir 0.
echo "violations avant la saisie : $violations_b9 (attendu 0)"
echo "violations du bras         : $(grep 'state tolerance violation' "$sortie/sim.log" | grep -c bras_controller) (attendu 0)"

kill -INT $sim 2>/dev/null
sleep 4
pkill -f "ign gazebo" 2>/dev/null
echo "=== B.9 et B.10 termines ==="
