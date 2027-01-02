#!/bin/bash
# test_04_pick_action.sh — Étape 5 :
# Valide l'action `pick` via `/clawbot/execute_skill` dans Gazebo (`pince.sdf`, `autorite:=etat`) :
#   10 saisies avec balle de 4 cm (10/10 SUCCEEDED + levée >= 3 cm)
#   5 saisies sans balle (5/5 refusées GRASP_NOT_CONFIRMED)
set -euo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-carto}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
SORTIE_HOTE=${1:-$RACINE/docs/preuves/2027-01-02-saisie/etape5-actions}
mkdir -p "$SORTIE_HOTE"
REL_SORTIE=${SORTIE_HOTE#"$RACINE"/}
SORTIE_CONT="/ws/$REL_SORTIE"

if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

nom="clawbot-pick-action-$$"
trap 'docker stop '"$nom"' >/dev/null 2>&1 || true' EXIT

docker run --rm --name "$nom" --network host --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1 \
    -e NVIDIA_DRIVER_CAPABILITIES=all \
    -e CLAWBOT_HEADLESS_RENDERING=true -e EGL_PLATFORM=surfaceless \
    -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro \
    -v "$JETON_SIM:$JETON_SIM:ro" \
    -v "$RACINE":/ws -w /ws --entrypoint bash "$IMAGE" -lc "
set -eo pipefail
source /opt/ros/humble/setup.bash
colcon build --build-base /tmp/b --install-base /tmp/i > /tmp/b.log 2>&1 || { tail -20 /tmp/b.log; exit 1; }
source /tmp/i/setup.bash
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

timeout 1800 ros2 launch clawbot_sim sim.launch.py backend:=sim headless:=true \
    pose_initiale:=transport monde:=pince.sdf jeton_operateur:=$JETON_SIM \
    autorite:=etat odometrie:=ekf > $SORTIE_CONT/sim.log 2>&1 &
sim=\$!

for i in \$(seq 1 40); do
    sleep 5
    python3 /ws/scripts/frontiere/pret.py >/dev/null 2>&1 && { echo \"chaine prete \${i}x5s\"; break; }
done
python3 /ws/scripts/frontiere/attente_bras.py 180 > $SORTIE_CONT/attente.log 2>&1
tail -1 $SORTIE_CONT/attente.log

python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base > $SORTIE_CONT/preparation.json 2>&1
tail -1 $SORTIE_CONT/preparation.json

# Attendre que capability_manager annonce arm=ACTIVE
python3 - << 'PYARM'
import json, time, rclpy
from std_msgs.msg import String
rclpy.init(); n = rclpy.create_node('att_arm'); ok = [False]
def cb(m):
    try:
        d = json.loads(m.data)
        if isinstance(d, dict) and d.get('arm') == 'ACTIVE': ok[0] = True
    except Exception: pass
n.create_subscription(String, '/clawbot/capabilities/state', cb, 10)
fin = time.monotonic() + 30.0
while time.monotonic() < fin and not ok[0]: rclpy.spin_once(n, timeout_sec=0.1)
print('capacite arm ACTIVE:', ok[0], flush=True)
n.destroy_node(); rclpy.shutdown()
PYARM

python3 /ws/clawbot_sim/scripts/scenario_pick_action.py $SORTIE_CONT/pick_action.json
code=\$?

kill -INT \$sim 2>/dev/null || true
sleep 3
pkill -f '[i]gn gazebo' 2>/dev/null || true
exit \$code
"
