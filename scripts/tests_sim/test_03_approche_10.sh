#!/bin/bash
# test_03_approche_10.sh — Étape 4 :
# 1. Tests unitaires sans Gazebo (`test_approche_saisie.py`)
# 2. 10 approches en cinq temps dans Gazebo (`mission_saisie.sdf` + Nav2 + YOLOE-26 GPU)
set -euo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${CLAWBOT_IMAGE_YOLOE:-clawbot/lab-desktop:humble-yoloe26}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
SORTIE_HOTE=${1:-$RACINE/docs/preuves/2027-01-02-saisie/etape4-approche}
mkdir -p "$SORTIE_HOTE"
REL_SORTIE=${SORTIE_HOTE#"$RACINE"/}
SORTIE_CONT="/ws/$REL_SORTIE"

if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

echo "=== 1. Tests unitaires sans Gazebo ==="
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 -v "$RACINE":/ws -w /ws --entrypoint bash \
    clawbot/ci:humble -lc '
    source /opt/ros/humble/setup.bash
    PYTHONPATH="/ws/clawbot_executive:$PYTHONPATH" pytest -q clawbot_executive/test/test_approche_saisie.py
'

echo "=== 2. 10 approches en simulation (mission_saisie.sdf + YOLOE-26 GPU) ==="
nom="clawbot-approche-10-$$"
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

timeout 1800 ros2 launch clawbot_sim navigation.launch.py headless:=true monde:=mission_saisie.sdf \
    pose_initiale:=transport jeton_operateur:=$JETON_SIM > $SORTIE_CONT/nav.log 2>&1 &
nav=\$!

for i in \$(seq 1 60); do
    sleep 3
    grep -q 'Managed nodes are active' $SORTIE_CONT/nav.log 2>/dev/null && { echo \"nav2 actif \${i}x3s\"; break; }
done
sleep 5

python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
    --mesure-flux $SORTIE_CONT/flux.json > $SORTIE_CONT/preparation.json 2>&1
prep=\$?
tail -1 $SORTIE_CONT/preparation.json
[ \$prep -eq 0 ] || { kill -INT \$nav 2>/dev/null; exit \$prep; }

timeout 1700 ros2 launch clawbot_sim perception.launch.py repere_fixe:=odom \
    modele:=\$CLAWBOT_YOLOE_MODELE encodeur:=\$CLAWBOT_YOLOE_ENCODEUR \
    > $SORTIE_CONT/perception.log 2>&1 &
perc=\$!
sleep 8

python3 /ws/clawbot_sim/scripts/scenario_approche.py $SORTIE_CONT/approche_10.json
code=\$?

kill -INT \$perc \$nav 2>/dev/null || true
sleep 3
pkill -f '[i]gn gazebo' 2>/dev/null || true
exit \$code
"
