#!/usr/bin/env bash
# Campagne de démarrages : N lancements, un répertoire par essai, journaux hors du conteneur.
#
# Le défaut qu'on traque est intermittent et le journal vivait dans /tmp du conteneur jetable : chaque
# échec effaçait sa propre preuve. Le répertoire de campagne est monté dans le conteneur, donc les
# journaux, les faits et les verdicts survivent à l'essai.
#
# Variables : N (défaut 10), MONDE (piece.sdf), BACKEND (sim), SONDES (legeres|lourdes).
set -eo pipefail

RACINE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
N=${N:-10}
MONDE=${MONDE:-piece.sdf}
BACKEND=${BACKEND:-sim}
IMAGE=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble}
JETON=${CLAWBOT_JETON_SIM:-/tmp/clawbot_sim_jeton}
SONDES=${SONDES:-legeres}
HORO=$(date '+%Y%m%dT%H%M%S')
SORTIE="$RACINE/.campagne/$HORO"
ECHECS=0

[ -s "$JETON" ] || { echo "jeton absent : $JETON" >&2; exit 1; }
mkdir -p "$SORTIE"

{
    echo "horodatage: $(date -Is)"
    echo "commit: $(git -C "$RACINE" rev-parse HEAD)"
    echo "commit_sale: $(git -C "$RACINE" status --porcelain | wc -l) fichier(s)"
    echo "image: $IMAGE $(docker image inspect -f '{{.Id}}' "$IMAGE" 2>/dev/null | cut -c1-19)"
    echo "reseau: host, ROS_DOMAIN_ID=30, ROS_LOCALHOST_ONLY=1, GZ_PARTITION par essai"
    echo "charge: $(cut -d' ' -f1-3 /proc/loadavg)"
    if ssh -o BatchMode=yes -o ConnectTimeout=4 jetson@192.168.1.47 true 2>/dev/null; then
        echo "robot: joignable"
    else
        echo "robot: injoignable"
    fi
    echo "N=$N monde=$MONDE backend=$BACKEND sondes=$SONDES"
} | tee "$SORTIE/entete.txt"

for i in $(seq 1 "$N"); do
    essai="$SORTIE/essai-$(printf '%02d' "$i")"
    mkdir -p "$essai"
    echo "=== essai $i/$N ==="
    nom="campagne-$$-$i"
    args=(--rm --name "$nom" --network host --user "$(id -u):$(id -g)" -e HOME=/tmp
          -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1
          -e "GZ_PARTITION=campagne-$HORO-$i" -e "IGN_PARTITION=campagne-$HORO-$i"
          -v "$RACINE":/ws -w /ws -v "$JETON:$JETON:ro")
    if [ "$BACKEND" = sim ] && docker info 2>/dev/null | grep -qi nvidia; then
        args+=(--gpus all)
    fi
    echo "charge_avant: $(cut -d' ' -f1-3 /proc/loadavg)" > "$essai/meta.txt"
    echo "gazebo_avant: $(pgrep -cf '[i]gn gazebo')" >> "$essai/meta.txt"
    docker run "${args[@]}" --entrypoint bash "$IMAGE" -lc "
        source /opt/ros/humble/setup.bash || exit 1
        source install/setup.bash || exit 1
        ( timeout 200 ros2 launch clawbot_sim sim.launch.py backend:=$BACKEND headless:=true \
              monde:=$MONDE jeton_operateur:=$JETON > $essai/sim.log 2>&1 & )
        python3 /ws/clawbot_sim/scripts/mesure_demarrage.py --sortie $essai --monde $MONDE \
            --limite 120 --sondes $SONDES
    " || ECHECS=$((ECHECS + 1))
    # État propre garanti entre essais : le conteneur est --rm, mais un serveur Gazebo survivant
    # partagerait /clock avec l'essai suivant (constaté le 2026-12-31).
    docker rm -f "$nom" >/dev/null 2>&1 || true
    pkill -f "ign gazebo -s" >/dev/null 2>&1 || true
done

/usr/bin/python3 - "$SORTIE" <<'PY'
import json
import pathlib
import sys

racine = pathlib.Path(sys.argv[1])
fichiers = sorted(racine.glob("essai-*/verdict.json"))
verts = sum(1 for f in fichiers if json.loads(f.read_text())["statut"] == "vert")
print(f"=== bilan : {verts}/{len(fichiers)} verts (indetermine compte comme un echec) ===")
for f in fichiers:
    v = json.loads(f.read_text())
    if v["statut"] != "vert":
        print(f"  {f.parent.name}: {v['statut']} — {v['motif']}")
PY
[ "$ECHECS" -eq 0 ] || exit 1
