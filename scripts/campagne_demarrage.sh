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
# Image par défaut : celle qui porte le correctif d'attente URDF bornée (gz_ros2_control 0.7.21).
IMAGE=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-urdf}
IMAGE_DEBUG=${CLAWBOT_IMAGE_DEBUG:-clawbot/debug:jammy}
JETON=${CLAWBOT_JETON_SIM:-/tmp/clawbot_sim_jeton}
SONDES=${SONDES:-legeres}
# Moteur de rendu : cpu (défaut historique), ecran (GPU + écran de la station), headless (GPU + EGL).
# Le 2027-01-01, toutes les campagnes tournaient en `cpu`, c'est-à-dire llvmpipe : 2 Hz de scan.
RENDU=${RENDU:-headless}
XAUTH=${XAUTHORITY:-/run/user/1000/gdm/Xauthority}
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
    # Le répertoire est monté sous /ws dans le conteneur : la sonde doit recevoir le chemin *du
    # conteneur*, pas le chemin de l'hôte (sinon elle tente d'écrire dans /home/omar, absent).
    essai_ws="/ws/.campagne/$HORO/essai-$(printf '%02d' "$i")"
    mkdir -p "$essai"
    echo "=== essai $i/$N ==="
    nom="campagne-$$-$i"
    args=(--rm --name "$nom" --network host --user "$(id -u):$(id -g)" -e HOME=/tmp
          -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1
          # Fortress lit IGN_PARTITION et IGN_IP (`libignition-transport11.so` ne contient que ces
          # deux noms, vérifié le 2027-01-01) ; GZ_PARTITION est inerte ici et n'est gardé que pour
          # une image Garden+. IGN_IP=127.0.0.1 borne la découverte à la boucle locale, ce qui rend
          # l'isolation par essai réelle au lieu de décorative.
          -e "GZ_PARTITION=campagne-$HORO-$i" -e "IGN_PARTITION=campagne-$HORO-$i"
          -e IGN_IP=127.0.0.1
          -e "POSE_SONDE_LOURDE=${POSE_SONDE_LOURDE:-0}"
          -v "$RACINE":/ws -w /ws -v "$JETON:$JETON:ro")
    if [ "$BACKEND" = sim ] && docker info 2>/dev/null | grep -qi nvidia; then
        args+=(--gpus all)
    fi
    # Rendu : sans ces réglages, la bibliothèque GL du conteneur retombe sur Mesa (llvmpipe) et le
    # LiDAR ne tient pas 10 Hz. `ecran` passe par GLX sur l'écran de la station ; `headless` par
    # l'EGL device, en montant l'ICD NVIDIA de l'hôte (celui de l'image ne contient que Mesa).
    case "$RENDU" in
        ecran)
            args+=(-e NVIDIA_DRIVER_CAPABILITIES=all -e DISPLAY="${DISPLAY:-:1}"
                   -e XAUTHORITY=/tmp/.Xauthority -v /tmp/.X11-unix:/tmp/.X11-unix
                   -v "$XAUTH:/tmp/.Xauthority:ro")
            ;;
        headless)
            args+=(-e NVIDIA_DRIVER_CAPABILITIES=all -e CLAWBOT_HEADLESS_RENDERING=true
                   -e EGL_PLATFORM=surfaceless
                   -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro)
            ;;
        cpu) : ;;
        *) echo "RENDU inconnu : $RENDU (cpu|ecran|headless)" >&2; exit 2 ;;
    esac
    echo "charge_avant: $(cut -d' ' -f1-3 /proc/loadavg)" > "$essai/meta.txt"
    echo "gazebo_avant: $(pgrep -cf '[i]gn gazebo')" >> "$essai/meta.txt"
    echo "rendu_demande: $RENDU" >> "$essai/meta.txt"
    echo "gpu_avant: $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader 2>/dev/null | head -1)" >> "$essai/meta.txt"
    echo "lancement_debut: $(date '+%H:%M:%S')" >> "$essai/meta.txt"
    # Capture d'échec : le serveur bloqué n'existe que tant que le conteneur vit. Un observateur
    # attend le drapeau posé par capture_echec.sh, puis attache gdb depuis un conteneur d'appoint
    # (l'image de simulation n'a pas gdb), avant que le conteneur de l'essai ne meure.
    rm -f "$essai/capture-demande"
    (
        for _ in $(seq 1 300); do
            [ -f "$essai/capture-demande" ] && break
            sleep 1
        done
        [ -f "$essai/capture-demande" ] || exit 0
        pid_serveur=$(docker exec "$nom" pgrep -f "ign gazebo -s" 2>/dev/null | head -1)
        docker run --rm --pid="container:$nom" --cap-add=SYS_PTRACE \
            -v "$RACINE":/ws -w /ws "$IMAGE_DEBUG" \
            -lc "gdb -p ${pid_serveur:-1} -batch -ex 'thread apply all bt' 2>&1 | head -400" \
            > "$essai/echec-gdb.txt" 2>&1 || echo "attachement gdb impossible" >> "$essai/echec-gdb.txt"
    ) &
    observateur=$!
    docker run "${args[@]}" --entrypoint bash "$IMAGE" -lc "
        source /opt/ros/humble/setup.bash || exit 1
        source install/setup.bash || exit 1
        bash /ws/clawbot_sim/scripts/verifier_rendu.sh >> $essai_ws/meta.txt 2>&1 || true
        ( timeout 200 ros2 launch clawbot_sim sim.launch.py backend:=$BACKEND headless:=true \
              monde:=$MONDE jeton_operateur:=$JETON > $essai_ws/sim.log 2>&1 & )
        python3 /ws/clawbot_sim/scripts/mesure_demarrage.py --sortie $essai_ws --monde $MONDE \
            --limite 120 --sondes $SONDES
        bash /ws/clawbot_sim/scripts/capture_echec.sh $essai_ws $MONDE || true
        nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader >> $essai_ws/meta.txt 2>/dev/null || true
    " || ECHECS=$((ECHECS + 1))
    kill "$observateur" 2>/dev/null || true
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
