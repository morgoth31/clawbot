#!/usr/bin/env bash
# Capture d'échec : que fait le serveur Gazebo au moment où le démarrage échoue ?
#
# Appelée *dans* le conteneur de l'essai, juste après la sonde et avant que le conteneur ne meure —
# c'est la seule fenêtre où le serveur bloqué existe encore. Elle n'arrête rien et ne relance rien :
# elle lit, horodate et écrit.
#
#   1. /stats du monde  → la simulation avance-t-elle ? est-elle en pause ? itérations ?
#   2. threads          → état, wchan, syscall de chaque thread du serveur
#   3. CPU              → top -H, charge
#   4. journal de rendu → les 40 dernières lignes du serveur
#   5. capture-demande  → drapeau lu par l'hôte, qui attache gdb par un conteneur d'appoint
#
# Usage : capture_echec.sh <repertoire_essai> <monde>
set -o pipefail

essai=${1:?repertoire de essai attendu}
# Le nom de monde est le *stem* du fichier : `ign service -s /world/piece.sdf/stats` ne répond pas,
# la vraie forme est `/world/piece/stats`. Constaté sur la première capture du 2027-01-01.
monde=${2:-piece.sdf}
monde=${monde%.sdf}

[ -f "$essai/verdict.json" ] || { echo "capture_echec : verdict absent, rien à faire"; exit 0; }
statut=$(sed -n 's/.*"statut": *"\([a-z]*\)".*/\1/p' "$essai/verdict.json" | head -1)
[ "$statut" = "vert" ] && { echo "capture_echec : essai vert, rien à faire"; exit 0; }

echo "capture_echec : essai $statut — collecte dans $essai" >&2

# 1. /stats : la source la plus directe pour distinguer « en pause » de « bloqué ».
{
    echo "=== /world/$monde/stats ==="
    # `-r ''` est obligatoire : sans lui, l'outil imprime son aide au lieu d'émettre la requête —
    # constaté sur deux captures le 2027-01-01, où /stats « répondait » par un mode d'emploi.
    timeout 20 ign service -s "/world/$monde/stats" -r '' \
        --reqtype ignition.msgs.Empty --reptype ignition.msgs.Message --timeout 4000 2>&1 | head -20
    echo "=== /world/$monde/clock (2 messages, 10 s max) ==="
    timeout 10 ign topic -e -t "/world/$monde/clock" -n 2 2>&1 | head -20
    # Les deux services de la chaîne de pose : `create` (ros_gz_sim) et `state` (SceneBroadcaster).
    # Hypothèse à confronter : c'est `create` qui ne répond pas, donc le modèle n'existe jamais et le
    # broadcaster expire en attendant un état qui ne viendra pas.
    for service in create state scene/info; do
        echo "=== service /world/$monde/$service ==="
        timeout 10 ign service -i -s "/world/$monde/$service" 2>&1 | head -6
    done
} > "$essai/echec-stats.txt" 2>&1

# 2 bis. L'horloge avance-t-elle encore, dix secondes plus tard ? Le rtf de la sonde couvre toute la
# fenêtre de mesure, pas l'instant de la capture ; ce double relevé date l'avancement APRÈS la pose.
{
    echo "=== /clock après la pose : deux relevés à 10 s d'écart ==="
    for i in 1 2; do
        t=$(date +%s)
        v=$(timeout 6 ros2 topic echo /clock --once --field clock.sec 2>/dev/null | head -1)
        echo "releve $i à $(date '+%H:%M:%S') (t=$t) : clock.sec=${v:-aucune reponse}"
        if [ "$i" = 1 ]; then sleep 10; fi
    done
} >> "$dossier/echec-stats.txt" 2>&1

# 2 ter. Sortie BRUTE de la liste des modèles : c'est elle qui distingue « registre vidé » de
# « pas de réponse ». Sur un monde sain, 8 lignes non vides = 2 d'en-tête + 6 modèles ; quand le monde
# ne répond pas, seule la ligne « Requesting state for world [...]... » est écrite, soit 1.
{
    echo "=== ign model --list : sortie brute (cat -A) ==="
    timeout 12 ign model --list 2>/dev/null | cat -A | head -20
    echo "=== fin sortie brute ==="
} >> "$dossier/echec-stats.txt" 2>&1

# 2. Threads du serveur : état noyau, wchan et pile noyau quand elle est lisible.
pid=$(pgrep -f "ign gazebo -s" | head -1)
age=$(ps -o etimes= -p "${pid:-1}" 2>/dev/null | tr -d ' ')
{
    echo "=== capture débutée à $(date '+%H:%M:%S') ==="
    # L'âge du serveur dit si la capture regarde un serveur vivant ou le cadavre laissé par le
    # délai du lancement (200 s) : sans ce nombre, « aucun service annoncé » ne veut rien dire.
    echo "=== pid serveur : ${pid:-absent} (âge ${age:-inconnu} s) ==="
    if [ -n "${pid:-}" ]; then
        echo "--- threads ---"
        for t in /proc/"$pid"/task/*; do
            tid=$(basename "$t")
            nom=$(cat "$t/comm" 2>/dev/null)
            etat=$(sed -n 's/^\([A-Z]\).*/\1/p' "$t/stat" 2>/dev/null)
            wchan=$(cat "$t/wchan" 2>/dev/null)
            sysc=$(cat "$t/syscall" 2>/dev/null | cut -d' ' -f1)
            echo "$tid etat=$etat comm=$nom wchan=$wchan syscall=$sysc"
        done
        echo "--- processus et enfants ---"
        ps -eo pid,ppid,comm,args 2>/dev/null | grep -E "[i]gn gazebo|[i]gnition" | head -6
        echo "--- /proc/$pid/status (extraits) ---"
        grep -E "^(State|Threads|VmRSS)" /proc/"$pid"/status 2>/dev/null
        echo "--- /proc/$pid/stack (souvent réservé à root) ---"
        cat /proc/"$pid"/stack 2>&1 | head -5
    fi
} > "$essai/echec-threads.txt" 2>&1

# 3. CPU : qui consomme, et sur quel thread.
{
    echo "=== charge ==="
    cut -d' ' -f1-3 /proc/loadavg
    echo "=== top -H (10 premiers) ==="
    top -H -bn1 2>/dev/null | head -14
    echo "=== processus ign ==="
    ps -eo pid,ppid,stat,pcpu,pmem,comm,args 2>/dev/null | grep -E "[i]gn gazebo|[p]ython3.*mesure" | head -6
} > "$essai/echec-cpu.txt" 2>&1

# 4. Fin du journal de rendu : ce que le serveur disait juste avant.
{
    echo "=== 40 dernières lignes du serveur ==="
    tail -40 "$essai/sim.log" 2>/dev/null
    echo "=== décompte des messages d'erreur connus ==="
    for motif in "Timed out waiting for state" "Unable to open display" "Ogre2" "Failed to load" "segmentation"; do
        printf '%-32s %s\n' "$motif" "$(grep -c "$motif" "$essai/sim.log" 2>/dev/null)"
    done
} > "$essai/echec-journal.txt" 2>&1

# 5. Drapeau pour l'hôte : il attache gdb avant que ce conteneur ne meure.
touch "$essai/capture-demande"
echo "capture_echec : drapeau posé, attente de l'attachement gdb (90 s)" >&2
sleep 90
echo "capture_echec : fin" >&2
