#!/bin/bash
# hil-blanc.sh — HIL a blanc : deux conteneurs, un reseau dedie, aucun materiel.
#
#   clawbot-blanc-station : image SIM (Gazebo, pont, mcu_simule)  -> cote:=station
#   clawbot-blanc-robot   : image HIL (S1, skills, EKF)           -> cote:=robot
#
# `ROS_LOCALHOST_ONLY=0` dans ces deux conteneurs SEULEMENT, et le meme RMW des deux cotes
# (rmw_fastrtps_cpp, celui que l'image SIM porte) : deux RMW differents ne se parlent pas.
# Aucun `--network host`, aucun `--privileged`, aucun `/dev`.
#
# Usage : bash scripts/frontiere/hil-blanc.sh [dossier-resultats] [--garder]
set -o pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE_STATION=${IMAGE_STATION:-clawbot/lab-desktop:humble-carto}
IMAGE_ROBOT=${IMAGE_ROBOT:-clawbot/hil:2027-01-02-station}
RESEAU=clawbot-blanc
STATION=clawbot-blanc-station
ROBOT=clawbot-blanc-robot
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
RESULTATS=${1:-$RACINE/tests/frontiere/hil-blanc}
GARDER=non
[ "${2:-}" = "--garder" ] && GARDER=oui
mkdir -p "$RESULTATS"

nettoyer() {
    docker rm -f "$STATION" "$ROBOT" >/dev/null 2>&1
    [ "$GARDER" = oui ] || docker network rm "$RESEAU" >/dev/null 2>&1
}
nettoyer

if [ ! -f "$RACINE/.nuit/i/setup.bash" ]; then
    echo "install absent (.nuit/i) : compiler d'abord" >&2
    exit 1
fi
if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

docker network create "$RESEAU" >/dev/null || { echo "reseau impossible" >&2; exit 1; }

commun=(--network "$RESEAU" --user "$(id -u):$(id -g)" -e HOME=/tmp
        -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=0 -e RMW_IMPLEMENTATION=rmw_fastrtps_cpp
        -v "$RACINE":/ws:ro -v "$RESULTATS":/resultats -w /ws)
gpu=(--gpus all -e NVIDIA_DRIVER_CAPABILITIES=all -e CLAWBOT_HEADLESS_RENDERING=true
     -e EGL_PLATFORM=surfaceless
     -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro)

docker run -d --name "$STATION" "${commun[@]}" "${gpu[@]}" --entrypoint sleep "$IMAGE_STATION" infinity >/dev/null || exit 1
docker run -d --name "$ROBOT" "${commun[@]}" -v "$JETON_SIM:$JETON_SIM:ro" --entrypoint sleep "$IMAGE_ROBOT" infinity >/dev/null || exit 1

lancement() {
    local conteneur=$1 cote=$2
    docker exec -d "$conteneur" bash -lc "
        source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash || exit 1
        ros2 launch clawbot_sim sim.launch.py cote:=$cote backend:=sim monde:=piece.sdf \
            headless:=true odometrie:=ekf pose_initiale:=transport moteurs:=mcu \
            jeton_operateur:=$JETON_SIM > /resultats/$cote.log 2>&1"
}

echo "--- $(date +%H:%M:%S) lancement de la station puis du robot"
lancement "$STATION" station
sleep 8
lancement "$ROBOT" robot

echo "--- $(date +%H:%M:%S) attente du pont (cote station : modeles et topics)"
for i in $(seq 1 40); do
    sleep 5
    docker exec "$STATION" bash -lc "source /opt/ros/humble/setup.bash; timeout 10 ign model --list 2>/dev/null | grep -q clawbot" && { echo "modele pose apres $((i*5)) s"; break; }
done

echo "--- $(date +%H:%M:%S) visibilite croisee et /clock"
docker exec "$ROBOT" bash -lc "source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash; timeout 20 ros2 topic list" > "$RESULTATS/topics-robot.txt" 2>&1
docker exec "$STATION" bash -lc "source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash; timeout 20 ros2 topic list" > "$RESULTATS/topics-station.txt" 2>&1
grep -c . "$RESULTATS/topics-robot.txt" | sed 's/^/topics robot : /'
grep -c . "$RESULTATS/topics-station.txt" | sed 's/^/topics station : /'

echo "--- $(date +%H:%M:%S) verification des flux cote robot"
docker exec "$ROBOT" bash -lc "source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash; \
    python3 /ws/scripts/frontiere/hil_essais.py verif /resultats" 2>&1 | tee "$RESULTATS/verif.txt"
verif=$?

code=0
if [ $verif -eq 0 ]; then
    echo "--- $(date +%H:%M:%S) trajets et geste du bras (3 + 3 + 3)"
    docker exec "$ROBOT" bash -lc "source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash; \
        python3 /ws/scripts/frontiere/hil_essais.py trajets /resultats" 2>&1 | tee "$RESULTATS/trajets.txt"
    [ "${PIPESTATUS[0]}" -ne 0 ] && code=1
else
    echo "flux insuffisants : trajets non lances" >&2
    code=$verif
fi

if [ $verif -eq 0 ] && [ $code -eq 0 ]; then
    for essai in 1 2 3; do
        echo "--- $(date +%H:%M:%S) coupure reseau $essai/3"
        rm -f "$RESULTATS/parti"
        docker exec -d "$STATION" bash -lc "source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash; \
            python3 /ws/scripts/frontiere/hil_essais.py coupure /resultats /resultats/parti > /resultats/coupure-$essai.txt 2>&1"
        sleep 2
        docker exec -d "$ROBOT" bash -lc "source /opt/ros/humble/setup.bash && source /ws/.nuit/i/setup.bash; \
            python3 /ws/scripts/frontiere/hil_essais.py avance_longue /resultats /resultats/parti > /resultats/avance-$essai.txt 2>&1"
        for i in $(seq 1 30); do sleep 1; [ -f "$RESULTATS/parti" ] && break; done
        if [ ! -f "$RESULTATS/parti" ]; then echo "depart non constate, coupure $essai non faite" >&2; code=1; continue; fi
        sleep 1
        docker network disconnect "$RESEAU" "$ROBOT" >/dev/null 2>&1
        echo "reseau coupe : $(date +%H:%M:%S)"
        sleep 7
        docker network connect "$RESEAU" "$ROBOT" >/dev/null 2>&1
        echo "reseau retabli : $(date +%H:%M:%S)"
        cp -f "$RESULTATS/hil-coupure.json" "$RESULTATS/hil-coupure-$essai.json" 2>/dev/null
        cat "$RESULTATS/coupure-$essai.txt" 2>/dev/null | tail -2
    done
fi

if [ "$GARDER" != oui ]; then
    echo "--- $(date +%H:%M:%S) arret et suppression des conteneurs et du reseau"
    nettoyer
fi
echo "=== hil-blanc termine (code $code), mesures dans $RESULTATS ==="
exit $code
