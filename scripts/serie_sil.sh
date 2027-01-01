#!/bin/bash
# Série d'essais numérotés, sans relance. Le premier essai compile, les suivants réutilisent.
#   SERIE=ref-01 N=10 scripts/serie_sil.sh [--factice] --dx 0.30
# S'arrête au premier échec. CONTINUER=oui : va au bout (relevé du taux, jamais une preuve).
set -o pipefail
cd "$(dirname "$0")/.." || exit 2
N=${N:-10}; serie=${SERIE:?SERIE=<nom> attendu}; CONTINUER=${CONTINUER:-non}
mode=sil; arguments=()
for a in "$@"; do [ "$a" = --factice ] && mode=factice || arguments+=("$a"); done
sortie=".campagne/$serie"
[ -e "$sortie" ] && { echo "série $serie déjà présente : choisir un autre nom" >&2; exit 2; }
etat() { echo "$(git rev-parse HEAD) $(git status --porcelain --untracked-files=no | sha1sum)"; }
[ -n "$(git status --porcelain --untracked-files=no)" ] && { echo "arbre modifié : commiter d'abord" >&2; exit 2; }
mkdir -p "$sortie"; reference=$(etat); echecs=0
echo "serie=$serie n=$N mode=$mode arguments=${arguments[*]} commit=${reference%% *}" | tee "$sortie/serie.txt"
for i in $(seq 1 "$N"); do
    [ "$(etat)" = "$reference" ] || { echo "code changé pendant la série : série nulle" | tee -a "$sortie/serie.txt"; exit 3; }
    [ "$i" = 1 ] && compiler=oui || compiler=non
    nn=$(printf '%02d' "$i")
    CLAWBOT_SERIE_TAG="$serie" SIL_NUMERO="$i" COMPILER="$compiler" \
        ./clawbot "$mode" "${arguments[@]}" > "$sortie/essai-$nn.log" 2>&1
    code=$?
    echo "essai $nn code=$code $(date +%H:%M:%S)" | tee -a "$sortie/serie.txt"
    if [ "$code" != 0 ]; then
        echecs=$((echecs+1))
        [ "$CONTINUER" = oui ] || { echo "arrêt au premier échec" | tee -a "$sortie/serie.txt"; exit 1; }
    fi
    sleep 3
done
[ "$echecs" = 0 ]
