#!/bin/bash
# p508b.sh — banc P5-08 (20 essais) dans le conteneur SIM dans le conteneur SIM, avec EXACTEMENT l'environnement de
# rendu de commande_nav (GPU + EGL surfaceless). Le RTF mesure dans ce conteneur est ecrit
# par la preparation dans flux-<tentative>.json : c'est la preuve du rendu.
set -o pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE_SIM=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-carto}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
hote=${1:-$RACINE/tests/frontiere/p5082}
mkdir -p "$hote"
# Chemin DANS le conteneur : le depot est monte en /ws, /home/omar n'y existe pas.
sortie="/ws/tests/frontiere/p5082"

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

nom="clawbot-p508-$$"
trap 'docker stop '"$nom"' >/dev/null 2>&1 || true' EXIT
docker run --name "$nom" "${args[@]}" -v "$JETON_SIM:$JETON_SIM:ro" --entrypoint bash "$IMAGE_SIM" -lc "
    source /opt/ros/humble/setup.bash || exit 1
    colcon build --build-base /tmp/b --install-base /tmp/i > /tmp/b.log 2>&1 || { tail -20 /tmp/b.log; exit 1; }
    source /tmp/i/setup.bash
    bash /ws/scripts/frontiere/p508.sh $sortie
"
code=$?
echo "=== p508b termine (code $code) ==="
exit $code
