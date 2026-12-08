#!/usr/bin/env bash
# Demarre la chaine bras + cameras sur le ROBOT (a executer en ssh sur jetson).
#
#   scripts/arm_stack_up.sh                 # pont + camera Astra couleur + move_group
#   scripts/arm_stack_up.sh --cameras       # uniquement les cameras et le pont
#   scripts/arm_stack_up.sh --with-controller
#                                           # AJOUTE le controleur de trajectoire : le bras
#                                           # BOUGE (pose de repos supposee). Operateur present.
#
# Sans --with-controller, rien n'est commande au materiel : le pont est en lecture seule
# et move_group ne fait que planifier. C'est l'etat a laisser quand personne n'est devant
# le robot.
set -uo pipefail
cd "$(dirname "$0")/.."

CAMERAS_ONLY=false
WITH_CONTROLLER=false
while [ $# -gt 0 ]; do
  case "$1" in
    --cameras)          CAMERAS_ONLY=true; shift ;;
    --with-controller)  WITH_CONTROLLER=true; shift ;;
    -h|--help)          sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "option inconnue: $1" >&2; exit 2 ;;
  esac
done

export ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-28}
WS=/home/jetson/clawbot-dev
# Les setup.bash de ROS referencent des variables non definies : ils cassent sous `set -u`.
set +u
source /opt/ros/humble/setup.bash
source "$WS/install/setup.bash" 2>/dev/null || true
set -u

deja() { pgrep -f "$1" >/dev/null 2>&1; }
demarrer() {   # demarrer <motif> <log> <commande...>
  local motif="$1" log="$2"; shift 2
  if deja "$motif"; then echo "  deja actif : $motif"; return 0; fi
  nohup "$@" > "$log" 2>&1 &
  sleep "${ATTENTE:-6}"
  if deja "$motif"; then echo "  demarre    : $motif (journal $log)"; else
    echo "  ECHEC      : $motif — voir $log" >&2; tail -4 "$log" >&2; return 1; fi
}

echo "1. camera Astra couleur (/dev/video2, 640x480 YUYV, 10 Hz)"
# Le noeud du poignet occupe /dev/video0 : l'Astra est l'autre Sonix (SN0001).
demarrer "v4l2_camera_node.*SN0001" /tmp/astra_color.log \
  ros2 run v4l2_camera v4l2_camera_node --ros-args \
    -r image_raw:=/camera/color/image_raw -r camera_info:=/camera/color/camera_info \
    -p video_device:=/dev/v4l/by-id/usb-Sonix_Technology_Co.__Ltd._USB_2.0_Camera_SN0001-video-index0 \
    -p pixel_format:=YUYV -p "image_size:=[640,480]" -p "time_per_frame:=[1,10]" \
    -p output_encoding:=yuv422_yuy2 -p camera_frame_id:=camera_link

echo "2. pont lecture seule servo -> articulations"
demarrer "arm_state_bridge.py" /tmp/arm_state_bridge.log \
  python3 "$WS/scripts/arm_state_bridge.py"

if [ "$CAMERAS_ONLY" = true ]; then
  echo; echo "termine (--cameras) : ni MoveIt ni controleur lances."
  exit 0
fi

echo "3. move_group (planification seule, aucune execution)"
demarrer "move_group" /tmp/move_group.log \
  ros2 launch clawbot_moveit_config move_group.launch.py

if [ "$WITH_CONTROLLER" = true ]; then
  echo
  echo "   ATTENTION : le controleur de trajectoire commande les servos du bras."
  echo "   Il applique la pose de repos supposee (servos [90, 180, 0, 0, 90, 149])."
  echo "   Si le bras n'y est pas, il bougera a la premiere consigne."
  read -r -p "   Operateur present et zone degagee ? [oui/non] " reponse
  if [ "$reponse" != "oui" ]; then
    echo "   annule : controleur NON demarre."
  else
    sudo systemctl start clawbot-arm-controller.service
    sleep 4
    systemctl is-active clawbot-arm-controller.service
  fi
fi

echo
echo "verification :"
# `pipefail` + `timeout` font echouer la ligne meme quand grep a trouve : on teste
# le contenu, pas le code de retour.
for t in /arm/servo_angles /arm/joint_states /camera/color/image_raw /wrist_camera/image_raw; do
  out=$( { timeout 7 ros2 topic hz "$t" 2>&1 | grep -m1 "average rate"; } || true )
  printf "  %-28s %s\n" "$t" "${out:-MUET}"
done
# La decouverte DDS met quelques secondes : on reessaie plutot que de conclure trop vite.
# Pas de tube ici : avec `pipefail`, grep -q qui sort au premier match envoie SIGPIPE
# a ros2, le tube est declare en echec et le service parait absent alors qu'il existe.
out=absent
for _ in 1 2 3 4 5; do
  liste=$( { timeout 8 ros2 service list 2>/dev/null; } || true )
  case "$liste" in *"/compute_ik"*) out=present; break ;; esac
  sleep 2
done
printf "  %-28s %s\n" "/compute_ik" "$out"
