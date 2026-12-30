#!/usr/bin/env bash
# Geste opérateur en simulation : créer le jeton qui autorise l'armement de S1.
#
# Le jeton fait au moins 16 caractères — c'est la règle de `_load_operator_token` : plus
# court, il est considéré comme absent, et S1 refuse tout armement (fail-closed). Il est
# lu à chaque appel de service, jamais mis en cache.
#
# Hermes-SIM n'a pas ce fichier : l'armement reste un geste humain, même en simulation.
set -eo pipefail

JETON=${1:-/tmp/clawbot_sim_jeton}
if [ -s "$JETON" ] && [ "$(wc -c < "$JETON")" -ge 16 ]; then
    echo "jeton déjà en place : $JETON"
    exit 0
fi
umask 077
head -c 24 /dev/urandom | base64 | tr -d '\n/+=' | head -c 24 > "$JETON"
echo "jeton opérateur créé : $JETON ($(wc -c < "$JETON") caractères, droits $(stat -c %a "$JETON"))"
