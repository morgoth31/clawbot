#!/bin/bash
# nav-s1.sh — navigate_to PAR S1, par l'action /clawbot/execute_skill.
#
# Dix buts, trois annulations, trois arrets d'urgence, un but hors de la piece.
# La pose de reference est celle de GAZEBO, comparee au but DEMANDE.
#
# Le gestionnaire de capacites est celui de sim.launch.py : en simulation la capacite
# `navigation` n'est pas geree par le service (mesure du 2027-01-02 :
# CAPABILITY_NOT_MANAGED, « lancer/arreter via le launch SIM ») ; elle est declaree
# `ready_when: /navigate_to_pose`. On attend donc cette action, pas un service.
#
# Avant le PBIT : la preparation exige 10 s de RTF >= 0,85 et /scan, /odom >= 8 Hz en
# temps reel (mesure ecrite dans flux-<tentative>.json). Apres un refus du PBIT, le
# defaut est verrouille : la simulation est relancee, pas le service rappele.
#
# Usage (dans le conteneur, /ws monte) : bash scripts/frontiere/nav-s1.sh [dossier]
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
[ -f /ws/.nuit/i/setup.bash ] && source /ws/.nuit/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1
sortie=${1:-/ws/tests/frontiere/nav-s1}
mkdir -p "$sortie"

nav=""
arreter_sim() {
    [ -n "$nav" ] && kill -INT $nav 2>/dev/null
    sleep 3
    pkill -f "[i]gn gazebo" 2>/dev/null
    nav=""
}

lancer_sim() {
    local n=$1
    timeout 3000 ros2 launch clawbot_sim navigation.launch.py headless:=true monde:=piece.sdf \
        pose_initiale:=transport jeton_operateur:=/tmp/clawbot_sim_jeton > "$sortie/nav-$n.log" 2>&1 &
    nav=$!
    sleep 2
    # Preuve du rendu : la ligne de commande de Gazebo, telle qu'elle tourne.
    ps -eo args | grep '[i]gn gazebo' | head -1 > "$sortie/ign-cmdline-$n.txt"
    echo "--- $(date +%H:%M:%S) attente de /odom (tentative $n)"
    for i in $(seq 1 60); do
        sleep 5
        python3 /ws/clawbot_sim/scripts/attente_odom.py 10 /odom >/dev/null 2>&1 && \
            { echo "base prete apres $((i * 5)) s"; break; }
    done
    echo "--- $(date +%H:%M:%S) attente de l'action /navigate_to_pose"
    local pret=non
    for i in $(seq 1 60); do
        sleep 5
        if ros2 action list 2>/dev/null | grep -q "^/navigate_to_pose$"; then
            pret=oui; echo "action presente apres $((i * 5)) s"; break
        fi
    done
    if [ "$pret" != oui ]; then
        echo "action /navigate_to_pose absente : arret" >&2
        arreter_sim
        return 1
    fi
    # Nav2 demarre vingt secondes apres SLAM ; on laisse la bascule des cycles se faire.
    sleep 25
    return 0
}

echo "--- $(date +%H:%M:%S) serveur de skills"
timeout 3600 ros2 run clawbot_executive skill_server --ros-args \
    -p registre:=/ws/clawbot_executive/config/skills.yaml > "$sortie/skills.log" 2>&1 &
sk=$!
sleep 8

prep=1
for tentative in 1 2 3; do
    lancer_sim "$tentative" || { kill $sk 2>/dev/null; exit 1; }
    echo "--- $(date +%H:%M:%S) preparation : mesure de flux puis PBIT (tentative $tentative)"
    python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
        --mesure-flux "$sortie/flux-$tentative.json" \
        > "$sortie/preparation-$tentative.json" 2>&1
    prep=$?
    tail -1 "$sortie/preparation-$tentative.json"
    [ $prep -eq 0 ] && break
    if grep -q 'complete_pbit' "$sortie/preparation-$tentative.json"; then
        echo "PBIT refuse : defaut verrouille, relance de la simulation" >&2
        arreter_sim
        continue
    fi
    echo "preparation en echec (code $prep) : arret, aucun but envoye" >&2
    arreter_sim; kill $sk 2>/dev/null; exit $prep
done
if [ $prep -ne 0 ]; then
    echo "trois preparations refusees : aucun but envoye" >&2
    kill $sk 2>/dev/null
    arreter_sim
    exit $prep
fi

echo "--- $(date +%H:%M:%S) 17 buts"
python3 /ws/scripts/frontiere/nav_s1.py "$sortie" 2> "$sortie/nav_s1.log"
code=$?
echo "--- sortie de la sonde"
tail -14 "$sortie/nav_s1.log"

kill $sk 2>/dev/null
arreter_sim
echo "=== nav-s1 termine (code $code), mesures dans $sortie/nav_s1.json ==="
exit $code
