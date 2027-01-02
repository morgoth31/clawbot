#!/bin/bash
# entree.sh — point d'entrée du conteneur HIL, côté robot.
#
# Ce script ne lance AUCUN scénario : il prépare le terrain, prouve l'isolation, puis
# attend. Les nœuds du côté robot sont lancés par `ros2 launch clawbot_sim sim.launch.py
# cote:=robot`, à la demande, pour qu'un conteneur qui démarre ne mette jamais la base en
# mouvement tout seul.
#
# Rien n'est compilé ici : les paquets `clawbot_*` viennent du dépôt monté, en lecture
# seule. Une compilation écrirait dans l'arbre et invaliderait la preuve d'isolation.
set -o pipefail
source /opt/ros/humble/setup.bash || exit 1

: "${ROS_DOMAIN_ID:=30}"
export ROS_DOMAIN_ID
: "${RMW_IMPLEMENTATION:=rmw_cyclonedds_cpp}"
export RMW_IMPLEMENTATION
: "${ROS_LOCALHOST_ONLY:=0}"
export ROS_LOCALHOST_ONLY

# Le dépôt est monté en /ws, en lecture seule. S'il porte un install local, on s'en sert ;
# sinon on ne fait rien : sans install, il n'y a pas de nœud clawbot à lancer, et le dire
# vaut mieux que d'échouer sur un message obscur.
if [ -f /ws/install/setup.bash ]; then
    # shellcheck disable=SC1091
    source /ws/install/setup.bash
    echo "entree HIL : install du depot monte"
else
    echo "entree HIL : aucun install dans /ws — seuls les paquets ROS systeme sont disponibles"
fi

echo "entree HIL : domaine ${ROS_DOMAIN_ID}, RMW ${RMW_IMPLEMENTATION}, " \
     "interface $(grep -o 'name="[^"]*"' /etc/cyclonedds-hil.xml | head -1 | cut -d'"' -f2)"

bash /opt/hil/preuve_isolation.sh || {
    echo "entree HIL : isolation NON prouvee, arret avant tout lancement" >&2
    exit 1
}

echo "entree HIL : pret. Aucun noeud lance. Voir ./clawbot hil --blanc."
# Sans argument : on reste disponible pour `docker exec`. Avec un argument : on l'exécute.
if [ "$#" -gt 0 ]; then
    exec "$@"
fi
exec sleep infinity
