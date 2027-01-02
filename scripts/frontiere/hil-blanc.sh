#!/bin/bash
# hil-blanc.sh — HIL à blanc : station et robot dans deux conteneurs, sur un réseau privé.
#
#   station : Gazebo, pont, capteurs, carte moteurs simulée   (cote:=station)
#   robot   : S1, sûreté, bras, EKF, exécutif                 (cote:=robot)
#
# Quatre sessions, chacune avec une simulation neuve et réarmée :
#   1. latence, puis 3 avances, 3 rotations, 3 gestes du bras ;
#   2 à 4. réseau coupé en plein trajet : la base simulée doit s'arrêter seule.
#
# Aucun périphérique, aucun --privileged, aucun réseau de l'hôte, domaine 30.
# Usage : bash scripts/frontiere/hil-blanc.sh [dossier-de-résultats]
set -o pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE_STATION=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-carto}
IMAGE_ROBOT=${CLAWBOT_IMAGE_HIL:-clawbot/hil:2027-01-02-station}
JETON_SIM=${CLAWBOT_JETON_SIM:-/tmp/clawbot_sim_jeton}
SORTIE=${1:-$RACINE/tests/frontiere/hil-blanc}
RESEAU=clawbot-blanc; STATION=clawbot-blanc-station; ROBOT=clawbot-blanc-robot
ESSAIS=/ws/scripts/frontiere/hil_essais.py
# Chemins vus par les deux côtés.
RES=/resultats
ENV_ROS='source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash || exit 1; cd /tmp;'

h() { date +%H:%M:%S; }

# --- les cinq gestes qui dépendent de Docker ; HIL_ADAPTATEUR peut les remplacer ------------
verifier() {
    docker image inspect "$IMAGE_STATION" "$IMAGE_ROBOT" >/dev/null || return 1
    [ -s "$JETON_SIM" ] || { echo "jeton absent : $JETON_SIM" >&2; return 1; }
    [ -f "$RACINE/.nuit/i/setup.bash" ] || { echo "compilation absente : .nuit/i" >&2; return 1; }
}
fermer() {
    docker rm -f "$STATION" "$ROBOT" >/dev/null 2>&1
    docker network rm "$RESEAU" >/dev/null 2>&1
    return 0
}
ouvrir() {
    docker network create "$RESEAU" >/dev/null || return 1
    local commun=(--network "$RESEAU" --user "$(id -u):$(id -g)" -e HOME=/tmp
                  -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=0 -e CLAWBOT_HIL_BLANC=1
                  -e RMW_IMPLEMENTATION=rmw_fastrtps_cpp
                  -v "$RACINE":/ws:ro -v "$SORTIE":$RES -w /tmp --entrypoint sleep)
    local gpu=(--gpus all -e NVIDIA_DRIVER_CAPABILITIES=all -e CLAWBOT_HEADLESS_RENDERING=true
               -e EGL_PLATFORM=surfaceless
               -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro)
    docker run -d --name "$STATION" "${commun[@]}" "${gpu[@]}" "$IMAGE_STATION" infinity >/dev/null &&
    docker run -d --name "$ROBOT" "${commun[@]}" -v "$JETON_SIM:$JETON_SIM:ro" "$IMAGE_ROBOT" infinity >/dev/null
}
dans() { docker exec "$1" bash -c "$ENV_ROS $2"; }
couper() { docker network disconnect "$RESEAU" "$ROBOT"; }
# shellcheck disable=SC1090
[ -n "${HIL_ADAPTATEUR:-}" ] && source "$HIL_ADAPTATEUR"

session() {        # simulation neuve, armée ; $1 = nom
    fermer; ouvrir || { echo "$(h) conteneurs impossibles" >&2; return 1; }
    local args="backend:=sim monde:=piece.sdf headless:=true odometrie:=ekf autorite:=etat
                pose_initiale:=transport moteurs:=mcu jeton_operateur:=$JETON_SIM"
    args=$(echo $args)
    # Le robot d'abord : Gazebo attend sa description pour charger les contrôleurs.
    dans "$ROBOT" "ros2 launch clawbot_sim sim.launch.py cote:=robot $args" > "$SORTIE/$1-robot.log" 2>&1 &
    sleep 6
    dans "$STATION" "ros2 launch clawbot_sim sim.launch.py cote:=station $args" > "$SORTIE/$1-station.log" 2>&1 &
    echo "$(h) session $1 : attente des contrôleurs"
    # Lecture du journal, et non appel au gestionnaire de contrôleurs : il vit dans Gazebo, et
    # une question posée pendant la découverte réseau a fait planter Gazebo (2027-01-02,
    # « failed to send response: cannot publish data »).
    local pret=non
    for _ in $(seq 1 120); do
        grep -q "activated.*doigts_controller" "$SORTIE/$1-station.log" && { pret=oui; break; }
        grep -qE "ign-[0-9]+\]: process has died" "$SORTIE/$1-station.log" && break
        sleep 2
    done
    [ $pret = oui ] || { echo "$(h) contrôleurs absents, voir $1-station.log" >&2; return 1; }
    sleep 5
    dans "$ROBOT" "timeout 200 python3 ${PREPARER:-/ws/clawbot_sim/scripts/preparer_transport_sim.py} --armer-base" > "$SORTIE/$1-preparation.json" 2>&1
    local code=$?
    echo "$(h) préparation (code $code) : $(tail -1 "$SORTIE/$1-preparation.json")"
    return $code
}

mkdir -p "$SORTIE" && verifier || exit 1
rm -f "$SORTIE"/{parti,coupe,releve,coupure}-* "$SORTIE"/{latence,trajets}.json
trap fermer EXIT
bilan=0

if session trajets; then
    dans "$STATION" "timeout 900 python3 $ESSAIS echo $RES" > "$SORTIE/echo.log" 2>&1 &
    echo "$(h) latence, 60 s"
    dans "$ROBOT" "timeout 200 python3 $ESSAIS latence $RES" || bilan=1
    echo "$(h) trajets et gestes"
    dans "$ROBOT" "timeout 700 python3 $ESSAIS trajets $RES" || bilan=1
else
    bilan=1
fi

for i in 1 2 3; do
    session "coupure$i" || { bilan=1; continue; }
    dans "$STATION" "timeout 200 python3 $ESSAIS releve $RES $i" > "$SORTIE/releve-$i.log" 2>&1 &
    fil=$!
    sleep 4
    dans "$ROBOT" "timeout 120 python3 $ESSAIS avance $RES $i" > "$SORTIE/avance-$i.log" 2>&1 &
    for _ in $(seq 1 300); do [ -e "$SORTIE/parti-$i" ] && break; sleep 0.2; done
    if [ ! -e "$SORTIE/parti-$i" ]; then
        echo "$(h) coupure $i : la base n'est pas partie, $(tail -1 "$SORTIE/avance-$i.log")" >&2
        bilan=1; kill $fil 2>/dev/null; continue
    fi
    avant=$(date +%s.%N); couper; apres=$(date +%s.%N)
    echo "$avant $apres" > "$SORTIE/coupe-$i.tmp" && mv "$SORTIE/coupe-$i.tmp" "$SORTIE/coupe-$i.txt"
    wait $fil
    dans "$STATION" "python3 $ESSAIS bilan $RES $i" || bilan=1
done

echo "$(h) === HIL à blanc terminé, code $bilan, mesures dans $SORTIE ==="
exit $bilan
