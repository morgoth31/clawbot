#!/bin/bash
# Enregistre l'essai J5 : rotations sur place, position constante.
#
#   outils/enregistrer_essai.sh <dossier_de_sortie> [duree_s]
#
# Domaine 28 : la commande est un **abonné** (ros2 bag record), elle ne publie rien. Aucun
# outil MCP, aucune consigne de mouvement : c'est l'opérateur qui tourne le robot au stick.
#
# Refuse de démarrer si /scan est muet (une mesure sur un bag vide ne dit rien) et vérifie à la
# fin que le bag contient des messages avant de rendre la main.
set -uo pipefail

SORTIE=${1:?usage : enregistrer_essai.sh <dossier> [duree_s]}
DUREE=${2:-300}
# /cmd_vel_safe : la consigne qui atteint réellement le pilote, un seul éditeur (l'arbitre).
# /cmd_vel n'est PAS enregistrable ainsi : ses éditeurs sont en QoS BEST_EFFORT et
# `ros2 bag record` s'abonne en RELIABLE — mesuré 0 message sur 4 786 consignes. Il a de plus
# deux éditeurs (joy_teleop et llm_bridge), donc sa valeur n'est pas attribuable.
TOPICS="/scan /odom /imu/data_raw /tf /tf_static /cmd_vel_safe"

set +u
source /opt/ros/humble/setup.bash
set -u
export ROS_DOMAIN_ID=28

mkdir -p "$SORTIE"
[[ -e "$SORTIE/essai" ]] && { echo "REFUS : $SORTIE/essai existe déjà" >&2; exit 2; }

# ── préalable : le stimulus existe-t-il ? ────────────────────────────────────────────────
premier=$(timeout 12 ros2 topic echo /scan --once --field header.stamp.sec 2>/dev/null | head -1)
if [[ -z "$premier" ]]; then
    echo "REFUS : aucun message sur /scan en 12 s — l'essai ne mesurerait rien." >&2
    exit 3
fi
echo "  /scan vivant (stamp $premier)"

echo "=== enregistrement $DUREE s dans $SORTIE/essai : $(date -Iseconds) ==="
timeout --signal=INT "$((DUREE + 15))" ros2 bag record -o "$SORTIE/essai" $TOPICS > "$SORTIE/record.log" 2>&1 &
PID=$!
sleep "$DUREE"
kill -INT "$PID" 2>/dev/null || true
wait "$PID" 2>/dev/null
sleep 3

if ! ros2 bag info "$SORTIE/essai" > "$SORTIE/info.txt" 2>&1; then
    echo "REFUS : le bag est illisible" >&2; tail -5 "$SORTIE/record.log" >&2; exit 4
fi
cat "$SORTIE/info.txt"
n=$(grep -c "Topic:" "$SORTIE/info.txt" || true)
echo "  $n topics enregistrés — $(date -Iseconds)"
[[ "$n" -ge 6 ]] || { echo "REFUS : moins de 4 topics, l'enregistrement est incomplet." >&2; exit 5; }
