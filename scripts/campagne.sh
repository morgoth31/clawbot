#!/bin/bash
# campagne.sh — lance tous les essais, range les preuves et les publie. Aucune décision à prendre.
#
#   bash scripts/campagne.sh                  tout
#   bash scripts/campagne.sh nav hil          seulement ces étapes
#   PUBLIER=non bash scripts/campagne.sh      sans commit ni envoi
#
# Étapes : tests pince nav coupure hil. Une étape qui échoue n'arrête pas les suivantes.
# Ne touche ni au Jetson, ni au domaine 28, ni à main. Ne crée aucun jeton.
set -o pipefail
cd "$(dirname "$0")/.." || exit 1
RACINE=$PWD
JETON=${CLAWBOT_JETON_SIM:-/tmp/clawbot_sim_jeton}
IMAGE_SIM=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-carto}
MARQUE=$(date +%Y-%m-%d-%Hh%M)
PREUVES=docs/preuves/campagne-$MARQUE
BRUT=tests/frontiere
ETAPES=${*:-tests pince nav coupure hil}

dire() { echo "[$(date +%H:%M:%S)] $*"; }
arret() { dire "ARRÊT : $*"; exit 2; }

[ -s "$JETON" ] || arret "jeton absent. Lance : clawbot_sim/scripts/operateur_jeton.sh $JETON"
docker image inspect "$IMAGE_SIM" >/dev/null 2>&1 || arret "image absente : $IMAGE_SIM"
[ "$(df --output=avail -BG . | tail -1 | tr -dc 0-9)" -ge 15 ] || arret "moins de 15 Go libres"
[ "$(git branch --show-current)" != main ] || arret "branche main : change de branche"
docker ps --format '{{.Names}}' | grep -q '^clawbot-' && arret "un conteneur clawbot tourne déjà : docker ps"
mkdir -p "$PREUVES" "$BRUT"
exec 9> "$BRUT/.campagne.verrou"; flock -n 9 || arret "une campagne tourne déjà"

# Les résultats précédents sont gardés, pas effacés ; leurs JSON n'étaient pas publiés.
if ls "$BRUT"/*/ >/dev/null 2>&1; then
    ancien=$BRUT/avant-$MARQUE; mkdir -p "$ancien"
    for d in "$BRUT"/*/; do case "$d" in */avant-*) ;; *) mv "$d" "$ancien/";; esac; done
    (cd "$ancien" && find . -name '*.json' -size -300k -print0 | xargs -0 -r cp --parents -t "$RACINE/$PREUVES" 2>/dev/null)
    for d in "$PREUVES"/*/; do [ -d "$d" ] && mkdir -p "$PREUVES/avant" && mv "$d" "$PREUVES/avant/" 2>/dev/null; done
fi

etape() {        # nom, durée maximale, commande…
    local nom=$1 duree=$2; shift 2
    case " $ETAPES " in *" $nom "*) ;; *) return 0 ;; esac
    dire "$nom : début (au plus $duree)"
    local debut; debut=$(date +%s)
    timeout --kill-after=60 "$duree" "$@" > "$BRUT/$nom.log" 2>&1
    local code=$?
    echo "$nom $code $(( $(date +%s) - debut ))" >> "$PREUVES/etapes.txt"
    docker ps -q --filter name=clawbot- | xargs -r docker stop >/dev/null 2>&1
    mkdir -p "$PREUVES/$nom"; tail -n 120 "$BRUT/$nom.log" > "$PREUVES/$nom/journal.txt"
    dire "$nom : fini, code $code. $(tail -n 1 "$BRUT/$nom.log" | cut -c1-150)"
}
ranger() {       # étape, dossier brut
    [ -d "$BRUT/$2" ] && find "$BRUT/$2" -maxdepth 1 \( -name '*.json' -o -name 'coupe-*.txt' \) \
        -size -900k -exec cp -t "$PREUVES/$1" {} + 2>/dev/null
}

compiler() {
    docker run --rm --name clawbot-campagne-build --user "$(id -u):$(id -g)" -e HOME=/tmp \
        -v "$RACINE":/ws -w /ws --entrypoint bash "$IMAGE_SIM" -c \
        'source /opt/ros/humble/setup.bash && colcon build --build-base /ws/.nuit/b --install-base /ws/.nuit/i'
}
image_robot() {  # image HIL corrigée ; à défaut, l'image de la station, et c'est écrit
    local nom=clawbot/hil:campagne
    if docker build -t "$nom" hil && docker run --rm --entrypoint bash "$nom" -c \
        'source /opt/ros/humble/setup.bash && command -v xacro && python3 -c "import cv2,yaml,jsonschema,rclpy,nav2_msgs,moveit_msgs,control_msgs,tf2_geometry_msgs"'
    then echo "$nom"; else echo "$IMAGE_SIM"; fi
}
hil() {
    CLAWBOT_IMAGE_HIL=$(image_robot 2>&1 | tee /dev/stderr | tail -n 1)
    export CLAWBOT_IMAGE_HIL
    echo "{\"image_robot\": \"$CLAWBOT_IMAGE_HIL\"}" > "$BRUT/image-robot.json"
    bash scripts/frontiere/hil-blanc.sh "$RACINE/$BRUT/hil-blanc"
}
export -f hil image_robot; export RACINE BRUT IMAGE_SIM

dire "compilation commune"
compiler > "$BRUT/compilation.log" 2>&1 || { tail -n 20 "$BRUT/compilation.log"; arret "compilation en échec"; }

etape tests   40m ./clawbot test
etape pince   50m bash scripts/frontiere/p508b.sh "$RACINE/$BRUT/p5082"
etape nav     50m bash scripts/frontiere/nav-s1b.sh
etape coupure 50m bash scripts/frontiere/mcu-banc.sh
etape hil     60m bash -c hil
ranger pince p5082; ranger nav nav-s1; ranger coupure mcu; ranger hil hil-blanc
[ -f "$BRUT/image-robot.json" ] && [ -d "$PREUVES/hil" ] && cp "$BRUT/image-robot.json" "$PREUVES/hil/"

python3 scripts/resumer_campagne.py "$PREUVES" | tee "$PREUVES/RESUME.md"

if [ "${PUBLIER:-oui}" = oui ]; then
    if grep -rIlE 'ghp_|github_pat_|BEGIN [A-Z ]*PRIVATE KEY' "$PREUVES" || grep -rIlFf "$JETON" "$PREUVES"; then
        arret "secret possible dans $PREUVES : rien n'est publié"
    fi
    git add "$PREUVES" && git commit -qm "preuve(campagne): $MARQUE" -- "$PREUVES" &&
        git push github "HEAD:$(git branch --show-current)" && dire "publié : $(git rev-parse --short HEAD)" ||
        dire "NON publié : les preuves sont dans $PREUVES"
fi
dire "campagne terminée"
