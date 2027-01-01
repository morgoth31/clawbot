#!/bin/bash
# Un essai sil ou factice, archivé. Appelé par ./clawbot DANS le conteneur :
#   essai_sil.sh <archive> --dx 0.30 --dy 0 --dyaw 0 --tolerance 0.03
# Environnement : BACKEND (sim|hil), MONDE, REFLEXE (true|false), JETON_SIM, COMPILER (oui|non),
# POSE_INITIALE (transport|zero)
# meta.json est écrit par un trap : un essai raté laisse toujours une trace.
# Codes : 10 compilation, 11 odométrie, 12 préparation du bras, sinon code du scénario.
set -o pipefail
essai=${1:?repertoire d archive attendu}; shift
mkdir -p "$essai" || exit 1

BACKEND=${BACKEND:-sim}; MONDE=${MONDE:-piece.sdf}; REFLEXE=${REFLEXE:-true}
COMPILER=${COMPILER:-oui}; POSE_INITIALE=${POSE_INITIALE:-transport}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
etape=demarrage; debut=$(date +%s); charge_debut=$(cut -d' ' -f1-3 /proc/loadavg)
scripts=/ws/clawbot_sim/scripts
arguments="$*"; pid_sim=''; pid_sonde=''

terminer() {
    local code=$?
    trap - EXIT
    [ -n "$pid_sonde" ] && kill -TERM "$pid_sonde" 2>/dev/null
    [ -n "$pid_sim" ] && kill -TERM -- "-$pid_sim" 2>/dev/null
    python3 - "$essai/meta.json" "$code" "$etape" "$(( $(date +%s) - debut ))" \
        "$charge_debut" "$(cut -d' ' -f1-3 /proc/loadavg)" "$BACKEND" "$MONDE" "$REFLEXE" \
        "$arguments" "${IGN_PARTITION:-}" "${IGN_IP:-}" <<'PY'
import json, sys
cles = ['code_sortie', 'derniere_etape', 'duree_s', 'charge_debut', 'charge_fin', 'backend',
        'monde', 'reflexe', 'arguments', 'ign_partition', 'ign_ip']
meta = dict(zip(cles, sys.argv[2:]))
meta['code_sortie'], meta['duree_s'] = int(meta['code_sortie']), int(meta['duree_s'])
json.dump(meta, open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
    exit "$code"
}
trap terminer EXIT
trap 'exit 143' TERM INT

if [ "$1" = "--simuler-echec" ]; then etape=simulation_echec; exit 1; fi

source /opt/ros/humble/setup.bash || exit 10
if [ "$COMPILER" = oui ]; then
    etape=compilation
    colcon build > "$essai/build.log" 2>&1 || { tail -5 "$essai/build.log" >&2; exit 10; }
fi
source install/setup.bash || exit 10

etape=lancement
[ "$BACKEND" = sim ] && bash "$scripts/verifier_rendu.sh" > "$essai/rendu.txt" 2>&1
# 900 s : la simulation doit survivre à la somme des délais ci-dessous, pas mourir au milieu.
setsid timeout 900 ros2 launch clawbot_sim sim.launch.py backend:="$BACKEND" headless:=true \
    monde:="$MONDE" jeton_operateur:="$JETON_SIM" reflexe_actif:="$REFLEXE" \
    pose_initiale:="$POSE_INITIALE" autorite:="${AUTORITE:-arbitre}" > "$essai/sim.log" 2>&1 &
pid_sim=$!

etape=attente_odom
timeout 160 python3 "$scripts/attente_odom.py" 150 /odom > "$essai/attente_odom.txt" 2>&1 || {
    [ "$BACKEND" = sim ] && timeout 20 ign model --list > "$essai/modeles.txt" 2>&1
    exit 11; }

etape=preparation
timeout 200 python3 "$scripts/preparer_transport_sim.py" \
    > "$essai/preparation.json" 2> "$essai/preparation.err" || exit 12

pose() { [ "$BACKEND" = sim ] && timeout 20 ign model -m clawbot -p > "$1" 2>&1; }
pose "$essai/pose_avant.txt"

etape=mouvement
python3 "$scripts/mesure_mouvement.py" --sortie "$essai/mouvement.json" --duree 300 \
    > "$essai/mouvement.log" 2>&1 &
pid_sonde=$!
sleep 3     # découverte ROS de la sonde avant l'envoi du goal
timeout 160 python3 "$scripts/scenario_deplacement.py" "$@" \
    > "$essai/scenario.json" 2> "$essai/scenario.err"
code=$?
sleep 1     # laisser passer les consignes nulles de fin de mouvement
kill -TERM "$pid_sonde" 2>/dev/null; wait "$pid_sonde" 2>/dev/null; pid_sonde=''
pose "$essai/pose_apres.txt"
etape=termine
exit "$code"
