#!/bin/bash
# test_02_perception_3d.sh — Étape 3, Test 2 :
# Lance Gazebo (piece.sdf, bras en transport) + perception.launch.py (YOLOE-26 sur GPU CUDA)
# puis exécute clawbot_sim/scripts/scenario_objets_3d.py (20 positions + contre-épreuve verte)
# et mesure la cadence réelle de /perception/detections avec Gazebo actif (critère >= 3,4 Hz).
set -euo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${CLAWBOT_IMAGE_YOLOE:-clawbot/lab-desktop:humble-yoloe26}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
SORTIE_HOTE=${1:-$RACINE/docs/preuves/2027-01-02-saisie/etape3-yoloe26}
mkdir -p "$SORTIE_HOTE"
REL_SORTIE=${SORTIE_HOTE#"$RACINE"/}
SORTIE_CONT="/ws/$REL_SORTIE"

if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

nom="clawbot-yoloe-3d-$$"
trap 'docker stop '"$nom"' >/dev/null 2>&1 || true' EXIT

docker run --rm --name "$nom" --network host --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1 \
    -e NVIDIA_DRIVER_CAPABILITIES=all \
    -e CLAWBOT_HEADLESS_RENDERING=true -e EGL_PLATFORM=surfaceless \
    -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro \
    -v "$JETON_SIM:$JETON_SIM:ro" \
    -v "$RACINE":/ws -w /ws --entrypoint bash "$IMAGE" -lc "
set -o pipefail
source /opt/ros/humble/setup.bash
colcon build --build-base /tmp/b --install-base /tmp/i > /tmp/b.log 2>&1 || { tail -20 /tmp/b.log; exit 1; }
source /tmp/i/setup.bash
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

timeout 600 ros2 launch clawbot_sim sim.launch.py headless:=true monde:=piece.sdf \
    pose_initiale:=transport jeton_operateur:=$JETON_SIM > $SORTIE_CONT/sim.log 2>&1 &
sim=\$!

for i in \$(seq 1 30); do
    sleep 3
    python3 /ws/clawbot_sim/scripts/attente_odom.py 5 /odom >/dev/null 2>&1 && { echo \"sim prete \${i}x3s\"; break; }
done
sleep 5

timeout 550 ros2 launch clawbot_sim perception.launch.py repere_fixe:=odom \
    modele:=\$CLAWBOT_YOLOE_MODELE encodeur:=\$CLAWBOT_YOLOE_ENCODEUR \
    > $SORTIE_CONT/perception.log 2>&1 &
perc=\$!

# Mesure de cadence /perception/detections sur 10 s après démarrage de YOLOE
python3 - << 'PYCAD' > $SORTIE_CONT/cadence.json
import json, time, rclpy
from vision_msgs.msg import Detection2DArray
rclpy.init()
n = rclpy.create_node('mesure_cadence_yoloe')
stamps = []
n.create_subscription(Detection2DArray, '/perception/detections', lambda m: stamps.append(time.monotonic()), 50)
fin_attente = time.monotonic() + 60.0
while time.monotonic() < fin_attente and not stamps:
    rclpy.spin_once(n, timeout_sec=0.1)
stamps.clear()
t0 = time.monotonic()
while time.monotonic() - t0 < 10.0:
    rclpy.spin_once(n, timeout_sec=0.05)
dt = time.monotonic() - t0
hz = round(len(stamps) / dt, 2) if dt > 0 else 0.0
print(json.dumps({'messages': len(stamps), 'fenetre_s': round(dt, 2), 'hz': hz, 'critere_hz': 3.4, 'ok': hz >= 3.4}))
n.destroy_node(); rclpy.shutdown()
PYCAD
cat $SORTIE_CONT/cadence.json

python3 /ws/clawbot_sim/scripts/scenario_objets_3d.py piece | tee $SORTIE_CONT/scenario_objets_3d.jsonl
code=\${PIPESTATUS[0]}

kill -INT \$perc \$sim 2>/dev/null || true
sleep 3
pkill -f '[i]gn gazebo' 2>/dev/null || true
exit \$code
"
