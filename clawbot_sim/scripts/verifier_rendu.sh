#!/usr/bin/env bash
# Quel moteur de rendu Gazebo utilise réellement le conteneur ?
#
# Le 2027-01-01, le conteneur de simulation annonçait « Unable to open display: . Trying to run in
# headless mode » puis rendait avec `llvmpipe` — c'est-à-dire en **logiciel, sur le CPU** — alors que
# le GPU était visible (`nvidia-smi` répondait) : le runtime NVIDIA ne monte les bibliothèques
# graphiques que si `NVIDIA_DRIVER_CAPABILITIES` les demande, et sa valeur par défaut est
# `compute,utility`. Sans elles, la bibliothèque GL du conteneur retombe sur Mesa.
#
# Ce script rend le fait visible au lancement, au lieu de le laisser deviner : il imprime le moteur
# OpenGL effectif et sort en erreur si c'est du logiciel.
#
# Usage : verifier_rendu.sh [--silencieux]
#   sortie 0 : rendu matériel (NVIDIA)
#   sortie 1 : rendu logiciel (Mesa/llvmpipe) — le scan ne tiendra pas la cadence du LiDAR réel
set -o pipefail

SILENCIEUX=false
[ "${1:-}" = "--silencieux" ] && SILENCIEUX=true

if ! command -v glxinfo >/dev/null 2>&1; then
    echo "rendu : inconnu (glxinfo absent de l'image)" >&2
    exit 2
fi

ligne=$(glxinfo -B 2>/dev/null | grep -m1 -E "OpenGL renderer string")
moteur=${ligne#*: }

case "$moteur" in
    *llvmpipe*|*softpipe*|*swrast*)
        $SILENCIEUX || echo "rendu : CPU (logiciel, $moteur) — /scan ne tiendra pas 10 Hz, réflexe et SLAM non représentatifs" >&2
        exit 1
        ;;
    NVIDIA*|*nvidia*)
        $SILENCIEUX || echo "rendu : GPU ($moteur)"
        exit 0
        ;;
    *)
        $SILENCIEUX || echo "rendu : autre ($moteur)" >&2
        exit 3
        ;;
esac
