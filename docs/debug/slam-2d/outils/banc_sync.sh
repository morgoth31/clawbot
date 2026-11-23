#!/bin/bash
# Banc SLAM déterministe : une passe de rejeu en mode synchrone.
#
#   outils/banc_sync.sh <domaine> <dossier_sortie> [paramètres -p ...]
#
# Ce que le script corrige par rapport à `scripts/ab_slam_toolbox.sh` (branche
# docs/REQ-DRV-012-ab-slam-2d), qui a produit la dispersion 45 / 120 cellules isolées :
#
#  * `sync_slam_toolbox_node` et `--rate 0.5` : tous les scans valides sont traités, dans
#    l'ordre, au lieu d'être sautés quand la file asynchrone est en retard ;
#  * aucun EKF au rejeu : le bag porte déjà /odom et /tf (2 982 /odom, 2 984 TF
#    odom->base_footprint). Une source de variation de moins, et le piège « EKF muet lancé
#    avant /clock » devient sans objet ;
#  * les nœuds sont lancés par leur **exécutable**, chaque processus dans son propre groupe
#    (`setsid`) : `kill` sur `ros2 run` ne tuait que le lanceur et laissait le nœud orphelin ;
#  * aucune attente sur une durée : on attend un **événement** (ligne « Using solver plugin »,
#    puis « pret » du compteur) avant de lancer le rejeu ; la carte est écrite à chaque /map,
#    donc aucune course avec la fin du bag ;
#  * arrêt par `kill -TERM -- -<pgid>`, puis -KILL après 5 s, et vérification par /proc qu'il
#    ne reste aucun processus dans le domaine.
set -uo pipefail

DOMAINE=${1:?usage : banc_sync.sh <domaine> <sortie> [params]}
SORTIE=${2:?usage : banc_sync.sh <domaine> <sortie> [params]}
shift 2

BAG=${BAG:-/home/jetson/.hermes/cache/scratch/slam_m01/bag2}
ICI=$(cd "$(dirname "$0")" && pwd)
RATE=${RATE:-0.5}
TOPDIR=$(cd "$ICI/../../.." && pwd)

if [[ "$DOMAINE" == "28" ]]; then
    echo "REFUS : 28 est le domaine du robot en production." >&2
    exit 2
fi
[[ -e "$BAG/metadata.yaml" ]] || { echo "bag introuvable : $BAG" >&2; exit 2; }

set +u
source /opt/ros/humble/setup.bash
set -u

SLAM=$(ros2 pkg prefix slam_toolbox)/lib/slam_toolbox/sync_slam_toolbox_node
SHIM=$(ros2 pkg prefix tf2_ros)/lib/tf2_ros/static_transform_publisher
[[ -x "$SLAM" ]] || { echo "exécutable absent : $SLAM" >&2; exit 2; }
[[ -x "$SHIM" ]] || { echo "exécutable absent : $SHIM" >&2; exit 2; }

mkdir -p "$SORTIE"
export ROS_DOMAIN_ID="$DOMAINE"

# ── garde : rien d'autre dans ce domaine ──────────────────────────────────────────────
occupe() {
    local p d
    for p in $(ps -eo pid=,args= | grep -E '[s]lam_toolbox|[e]kf_node|[r]os2 bag play' | awk '{print $1}'); do
        d=$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep '^ROS_DOMAIN_ID=' | cut -d= -f2)
        [[ "${d:-}" == "$DOMAINE" ]] && { echo "$p"; }
    done
}
if [[ -n "$(occupe)" ]]; then
    echo "REFUS : le domaine $DOMAINE est déjà occupé : $(occupe | tr '\n' ' ')" >&2
    exit 3
fi

arret_groupe() {   # $1 = pgid, $2 = nom
    local g=$1 nom=$2
    kill -TERM -- "-$g" 2>/dev/null
    for _ in $(seq 1 50); do
        kill -0 -- "-$g" 2>/dev/null || { echo "  $nom arrêté (TERM)"; return 0; }
        sleep 0.1
    done
    kill -KILL -- "-$g" 2>/dev/null
    sleep 0.5
    echo "  $nom tué (KILL après 5 s)"
}

echo "=== passe $SORTIE : domaine $DOMAINE, rate $RATE, $(date -Iseconds) ==="

# ── 0. le bag publie /scan en frame `laser` : la chaîne statique s'arrête à laser_link ──
# Sans ce relais, 100 % des scans sont jetés par le Message Filter de slam_toolbox
# (« frame 'laser' … queue is full »), sans autre erreur.
setsid "$SHIM" 0 0 0 0 0 0 laser_link laser > "$SORTIE/shim.log" 2>&1 &
PG_SHIM=$!
sleep 1
kill -0 "$PG_SHIM" 2>/dev/null || { echo "le shim TF n'a pas démarré :" >&2; tail -3 "$SORTIE/shim.log" >&2; exit 4; }
echo "  shim laser_link->laser (pgid $PG_SHIM)"

# ── 1. SLAM synchrone, paramètres de production ───────────────────────────────────────
setsid "$SLAM" --ros-args \
    -p base_frame:=base_link -p odom_frame:=odom -p map_frame:=map -p scan_topic:=/scan \
    -p mode:=mapping -p use_sim_time:=true -p resolution:=0.05 -p map_update_interval:=2.0 \
    -p minimum_travel_distance:=0.05 -p minimum_travel_heading:=0.05 -p minimum_time_interval:=0.1 \
    -p correlation_search_space_dimension:=0.8 -p min_laser_range:=0.15 -p max_laser_range:=8.0 \
    "$@" > "$SORTIE/slam.log" 2>&1 &
PG_SLAM=$!

pret=0
for _ in $(seq 1 400); do
    if grep -q "Using solver plugin" "$SORTIE/slam.log" 2>/dev/null; then pret=1; break; fi
    kill -0 "$PG_SLAM" 2>/dev/null || break
    sleep 0.1
done
if [[ "$pret" != 1 ]]; then
    echo "le SLAM n'a pas démarré (pas de « Using solver plugin ») :" >&2
    tail -5 "$SORTIE/slam.log" >&2
    arret_groupe "$PG_SLAM" slam; arret_groupe "$PG_SHIM" shim
    exit 4
fi
echo "  slam prêt (pgid $PG_SLAM)"

# ── 2. compteur (scans publiés, scans traités, carte) ─────────────────────────────────
setsid /usr/bin/python3 "$ICI/compteur_slam.py" --out "$SORTIE" > "$SORTIE/compteur.log" 2>&1 &
PG_COMPTEUR=$!
pret=0
for _ in $(seq 1 300); do
    grep -q "^pret" "$SORTIE/compteur.log" 2>/dev/null && { pret=1; break; }
    kill -0 "$PG_COMPTEUR" 2>/dev/null || break
    sleep 0.1
done
if [[ "$pret" != 1 ]]; then
    echo "le compteur n'est pas prêt :" >&2; tail -5 "$SORTIE/compteur.log" >&2
    arret_groupe "$PG_COMPTEUR" compteur; arret_groupe "$PG_SLAM" slam
    arret_groupe "$PG_SHIM" shim; exit 4
fi
echo "  compteur prêt (pgid $PG_COMPTEUR)"

# ── 3. rejeu ──────────────────────────────────────────────────────────────────────────
setsid timeout 1200 ros2 bag play "$BAG" --rate "$RATE" --clock \
    --topics /scan /odom /tf /tf_static > "$SORTIE/play.log" 2>&1 &
PG_PLAY=$!
wait "$PG_PLAY" 2>/dev/null
echo "  rejeu terminé (code $?)"

# 3 s de temps réel pour la dernière mise à jour de carte (2 s en temps simulé, qui ne
# s'écoule plus une fois le bag fini : la carte écrite est celle du dernier /map reçu).
sleep 3

arret_groupe "$PG_COMPTEUR" compteur
arret_groupe "$PG_SLAM" slam
arret_groupe "$PG_SHIM" shim

# ── 4. preuve de propreté ─────────────────────────────────────────────────────────────
reste=$(occupe)
if [[ -n "$reste" ]]; then
    echo "  ATTENTION : processus encore en vie dans le domaine $DOMAINE : $reste" >&2
else
    echo "  domaine $DOMAINE propre"
fi
grep -c "Message Filter dropping" "$SORTIE/slam.log" 2>/dev/null | sed 's/^/  scans jetes par le filtre TF : /'
cat "$SORTIE/compteur.log"
