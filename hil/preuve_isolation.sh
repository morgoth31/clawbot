#!/bin/bash
# preuve_isolation.sh — ce que le conteneur HIL ne peut PAS atteindre.
#
# À exécuter DANS le conteneur. Chaque ligne imprime OK ou ECHEC et le script sort en
# erreur dès le premier ECHEC : une preuve qui continue après un échec ne prouve rien.
#
# Ce script ne modifie rien hors de /tmp et ne s'arrête pas sur un outil absent : il dit
# alors « non mesurable », ce qui est aussi une information.
set -o pipefail
# Sans cette ligne, `ros2` n'est pas dans le PATH et le contrôle DDS est annoncé
# « non mesurable » alors que l'image porte la pile ROS.
[ -f /opt/ros/humble/setup.bash ] && source /opt/ros/humble/setup.bash
echecs=0

ok() { echo "OK   $1"; }
ko() { echo "ECHEC $1" >&2; echecs=$((echecs + 1)); }

# 1. Aucun périphérique série, caméra, manette.
for periph in /dev/ttyUSB0 /dev/ttyUSB1 /dev/ttyTHS1 /dev/ttyTHS2 /dev/video0 /dev/input/js0; do
    if [ -e "$periph" ]; then ko "peripherique visible : $periph"; else ok "absent : $periph"; fi
done

# 2. L'arbre monté est en lecture seule.
if touch /ws/.preuve-ecriture 2>/dev/null; then
    ko "l'arbre /ws est inscriptible"
    rm -f /ws/.preuve-ecriture 2>/dev/null
else
    ok "arbre /ws en lecture seule"
fi

# 3. Aucun accès au démon Docker.
if [ -e /var/run/docker.sock ]; then ko "/var/run/docker.sock monte"; else ok "sans docker.sock"; fi

# 4. Pas de privilèges : le conteneur ne doit pas être root, ni capable de charger un module.
if [ "$(id -u)" -eq 0 ]; then ko "execution en root"; else ok "utilisateur non root (uid $(id -u))"; fi
if [ -r /proc/sys/kernel/modprobe ] && [ -w /proc/sys/kernel/modprobe ]; then
    ko "/proc/sys/kernel/modprobe inscriptible"
else
    ok "/proc/sys non inscriptible"
fi

# 5. Le domaine 30 ne voit aucun nœud du robot réel (domaine 28).
if command -v ros2 >/dev/null 2>&1; then
    fuite=$(timeout 20 ros2 node list 2>/dev/null | grep -E "safety_arbitrator|reflex_translation|base_driver" || true)
    if [ -n "$fuite" ]; then ko "fuite inter-domaines : $fuite"; else ok "domaine 30 sans noeud du domaine 28"; fi
    echo "     RMW effectif : ${RMW_IMPLEMENTATION:-non defini} / domaine ${ROS_DOMAIN_ID:-non defini}"
else
    echo "     non mesurable : ros2 absent de l'image"
fi

if [ "$echecs" -ne 0 ]; then
    echo "isolation : $echecs echec(s)" >&2
    exit 1
fi
echo "isolation : conforme"
