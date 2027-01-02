#!/bin/bash
# run_all_sim_tests.sh — Script maître (Étape 6) :
# Enchaîne tous les tests (unitaires + Gazebo), continue après un échec, et écrit
# « pas de mesure » quand un résultat manque. Ne publie jamais sur GitHub (PUBLIER=non).
set -uo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
HORODATAGE=$(date '+%Y-%m-%d-%Hh%M')
DOSSIER="${1:-$RACINE/docs/preuves/${HORODATAGE}-campagne-saisie}"
mkdir -p "$DOSSIER"
RAPPORT="$DOSSIER/RESUME_TESTS.md"

{
    echo "# Campagne de tests simulation — $HORODATAGE"
    echo ""
    echo "- **Commit :** \`$(git -C "$RACINE" rev-parse --short HEAD)\`"
    echo "- **Branche :** \`$(git -C "$RACINE" branch --show-current)\`"
    echo "- **Date :** $(date '+%Y-%m-%d %H:%M:%S %Z')"
    echo ""
    echo "| Étape | Commande | Code | Durée | Résultat |"
    echo "|---|---|---|---|---|"
} > "$RAPPORT"

executer() {
    local nom=$1
    local cmd=$2
    local preuve=$3
    local t0 t1 duree code verdict
    t0=$(date +%s)
    echo "=== [$nom] $cmd ==="
    bash -c "cd '$RACINE' && $cmd" > "$DOSSIER/${nom}.log" 2>&1
    code=$?
    t1=$(date +%s)
    duree="$((t1 - t0))s"
    if [ -n "$preuve" ] && [ ! -s "$preuve" ]; then
        verdict="pas de mesure"
    elif [ "$code" -eq 0 ]; then
        verdict="CONFORME"
    else
        verdict="NON CONFORME (code $code)"
    fi
    echo "| $nom | \`$cmd\` | $code | $duree | $verdict |" >> "$RAPPORT"
    echo "--- [$nom] -> $verdict ($duree) ---"
}

executer "00_tests_unitaires" "./clawbot test" ""
executer "01_nav_s1" "bash scripts/frontiere/nav-s1b.sh '$DOSSIER/nav'" "$DOSSIER/nav/nav_s1.json"
executer "02_pince_p508" "bash scripts/frontiere/p508b.sh '$DOSSIER/pince'" "$DOSSIER/pince/p508.json"
executer "03a_yoloe26_gpu" "bash scripts/tests_sim/test_01_yoloe26_gpu.sh '$DOSSIER/yoloe'" "$DOSSIER/yoloe/test_01_yoloe26_gpu.json"
executer "03b_perception_3d" "bash scripts/tests_sim/test_02_perception_3d.sh '$DOSSIER/yoloe'" "$DOSSIER/yoloe/scenario_objets_3d.jsonl"
executer "04a_arret_support" "bash scripts/tests_sim/mesure_arret_support.sh '$DOSSIER/approche'" "$DOSSIER/approche/mesure_arret_support.json"
executer "04b_approche_10" "bash scripts/tests_sim/test_03_approche_10.sh '$DOSSIER/approche'" "$DOSSIER/approche/approche_10.json"
executer "05_pick_action" "bash scripts/tests_sim/test_04_pick_action.sh '$DOSSIER/pick'" "$DOSSIER/pick/pick_action.json"
executer "06_e2e_attraper_balle" "bash scripts/tests_sim/test_05_attraper_balle_e2e.sh '$DOSSIER/e2e'" "$DOSSIER/e2e/bilan_e2e.json"

cat "$RAPPORT"
