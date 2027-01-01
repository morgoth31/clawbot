#!/usr/bin/env bash
# Écrit le commit déployé dans /home/jetson/clawbot/commit.env, lu par clawbot-reflexes.service.
#
# Pourquoi ce fichier : le journal du Jetson est volatil et plafonné. La ligne de démarrage du
# réflexe (« commit ..., gabarit ..., lidar_x ... ») est la seule preuve durable de ce qui tournait ;
# encore faut-il qu'elle porte un commit. Un fichier d'environnement évite de réécrire l'unité
# systemd à chaque déploiement.
#
# Usage : ecrire_commit.sh [repertoire]   (défaut : /home/jetson/clawbot)
set -o pipefail

repertoire=${1:-/home/jetson/clawbot}
# `.git` est un fichier dans un worktree, un répertoire dans un clone : on teste l'existence.
[ -e "$repertoire/.git" ] || { echo "pas un dépôt git : $repertoire" >&2; exit 1; }

commit=$(git -C "$repertoire" rev-parse --short HEAD 2>/dev/null) || exit 1
dirty=$(git -C "$repertoire" status --porcelain --untracked-files=no 2>/dev/null | wc -l)
printf 'CLAWBOT_COMMIT=%s%s\n' "$commit" "$([ "$dirty" -gt 0 ] && echo "-sale")" > "$repertoire/commit.env"
echo "écrit : $repertoire/commit.env -> $(cat "$repertoire/commit.env")"
