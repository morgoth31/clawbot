#!/bin/bash
# essai_nav_ab.sh — Lance un essai de diagnostic Nav2/S1 (4 buts + hors-piece debut ou fin)
# avec l'enregistreur trace_nav.py à 5 Hz, dans une simulation neuve.
# Usage : bash scripts/tests_sim/essai_nav_ab.sh <debut|fin> <dossier_relatif>
set -o pipefail
POS=${1:?Usage: essai_nav_ab.sh <debut|fin> <dossier_relatif> [max_buts]}
REL=${2:?Usage: essai_nav_ab.sh <debut|fin> <dossier_relatif> [max_buts]}
MAX_BUTS=${3:-4}
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE_SIM=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-carto}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
mkdir -p "$RACINE/$REL"
sortie="/ws/$REL"

if docker ps --format '{{.Image}}' | grep -qx "$IMAGE_SIM"; then
    echo "un conteneur de $IMAGE_SIM tourne deja : arret" >&2
    exit 1
fi
if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

args=(--rm --network host --user "$(id -u):$(id -g)" -e HOME=/tmp
      -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1
      -e NVIDIA_DRIVER_CAPABILITIES=all
      -e CLAWBOT_HEADLESS_RENDERING=true -e EGL_PLATFORM=surfaceless
      -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro
      -v "$RACINE":/ws -w /ws)
docker info 2>/dev/null | grep -qi nvidia && args+=(--gpus all)

nom="clawbot-diag-nav-${POS}-$$"
trap 'docker stop '"$nom"' >/dev/null 2>&1 || true' EXIT
docker run --name "$nom" "${args[@]}" -v "$JETON_SIM:$JETON_SIM:ro" --entrypoint bash "$IMAGE_SIM" -lc "
    set -o pipefail
    source /opt/ros/humble/setup.bash || exit 1
    colcon build --build-base /tmp/b --install-base /tmp/i > /tmp/b.log 2>&1 || { tail -20 /tmp/b.log; exit 1; }
    source /tmp/i/setup.bash
    export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

    timeout 900 ros2 launch clawbot_sim navigation.launch.py headless:=true monde:=piece.sdf \
        pose_initiale:=transport jeton_operateur:=$JETON_SIM > $sortie/sim.log 2>&1 &
    nav=\$!

    echo '--- attente /odom'
    for i in \$(seq 1 60); do
        sleep 5
        python3 /ws/clawbot_sim/scripts/attente_odom.py 10 /odom >/dev/null 2>&1 && { echo \"base prete \${i}x5s\"; break; }
    done
    echo '--- attente Managed nodes are active'
    pret=non
    for i in \$(seq 1 60); do
        sleep 3
        if grep -q 'Managed nodes are active' $sortie/sim.log 2>/dev/null; then
            pret=oui; echo \"nav2 actif \${i}x3s\"; break
        fi
    done
    [ \"\$pret\" = oui ] || { kill -INT \$nav 2>/dev/null; exit 1; }
    sleep 5

    python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
        --mesure-flux $sortie/flux.json > $sortie/preparation.json 2>&1
    prep=\$?
    tail -1 $sortie/preparation.json
    [ \$prep -eq 0 ] || { kill -INT \$nav 2>/dev/null; exit \$prep; }

    python3 /ws/scripts/tests_sim/trace_nav.py $sortie/trace.jsonl > $sortie/trace.log 2>&1 &
    tracer=\$!
    sleep 1

    python3 /ws/scripts/frontiere/nav_s1.py $sortie --hors-piece $POS --max-buts $MAX_BUTS --sans-annulations --sans-arrets 2> $sortie/nav_s1.log
    code=\$?

    kill -INT \$tracer 2>/dev/null; wait \$tracer 2>/dev/null
    kill -INT \$nav 2>/dev/null; sleep 3; pkill -f '[i]gn gazebo' 2>/dev/null || true
    exit \$code
"
