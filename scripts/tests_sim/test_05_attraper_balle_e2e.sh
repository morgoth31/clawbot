#!/bin/bash
# test_05_attraper_balle_e2e.sh — Étape 6 :
# 10 essais nominaux + 2 essais négatifs, SIMULATION NEUVE (conteneur neuf) à chaque essai.
# Positions fixées dans clawbot_sim/config/positions_attraper_balle.json avant le premier essai.
# Critère : >= 8/10 saisies complètes, 2/2 refus négatifs, 0 contradiction entre juges, 0 violation S1.
set -uo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${CLAWBOT_IMAGE_YOLOE:-clawbot/lab-desktop:humble-yoloe26}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
SORTIE_HOTE=${1:-$RACINE/docs/preuves/2027-01-02-saisie/etape6-chaine-complete}
mkdir -p "$SORTIE_HOTE"
REL_SORTIE=${SORTIE_HOTE#"$RACINE"/}
SORTIE_CONT="/ws/$REL_SORTIE"
CONFIG_CONT="/ws/clawbot_sim/config/positions_attraper_balle.json"

if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

# Compilation unique dans un dossier temporaire partagé (aucune écriture dans /ws/install)
BUILD_TMP="/tmp/clawbot_e2e_build_$$"
INSTALL_TMP="/tmp/clawbot_e2e_install_$$"
mkdir -p "$BUILD_TMP" "$INSTALL_TMP"
trap 'rm -rf "$BUILD_TMP" "$INSTALL_TMP"' EXIT

echo "=== Compilation unique des 22 paquets ==="
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$RACINE":/ws -v "$BUILD_TMP":/tmp/b -v "$INSTALL_TMP":/tmp/i -w /ws \
    --entrypoint bash "$IMAGE" -lc '
    source /opt/ros/humble/setup.bash
    colcon build --build-base /tmp/b --install-base /tmp/i > /tmp/b/build.log 2>&1 || { tail -25 /tmp/b/build.log; exit 1; }
' || exit 1

lancer_un_essai() {
    local type_e=$1
    local idx=$2
    local tag=$3
    local nom="clawbot-e2e-${tag}-$$"
    echo "--- $(date +%H:%M:%S) Essai $tag ($type_e #$idx) ---"
    docker run --rm --name "$nom" --network host --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp \
        -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1 \
        -e NVIDIA_DRIVER_CAPABILITIES=all \
        -e CLAWBOT_HEADLESS_RENDERING=true -e EGL_PLATFORM=surfaceless \
        -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro \
        -v "$JETON_SIM:$JETON_SIM:ro" \
        -v "$INSTALL_TMP":/tmp/i:ro \
        -v "$RACINE":/ws -w /ws --entrypoint bash "$IMAGE" -lc "
        set -eo pipefail
        source /opt/ros/humble/setup.bash
        source /tmp/i/setup.bash
        export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

        timeout 420 ros2 launch clawbot_sim navigation.launch.py headless:=true \
            monde:=mission_saisie.sdf pose_initiale:=transport autorite:=etat \
            jeton_operateur:=$JETON_SIM > $SORTIE_CONT/${tag}_sim.log 2>&1 &
        nav=\$!

        pret=non
        for i in \$(seq 1 50); do
            sleep 3
            if grep -q 'Managed nodes are active' $SORTIE_CONT/${tag}_sim.log 2>/dev/null; then
                pret=oui; break
            fi
        done
        if [ \"\$pret\" != oui ]; then
            echo '{\"id\":\"$tag\",\"ok\":false,\"motif\":\"nav2_timeout\"}' > $SORTIE_CONT/${tag}.json
            kill -INT \$nav 2>/dev/null || true; sleep 2; pkill -f '[i]gn gazebo' 2>/dev/null || true
            exit 1
        fi
        python3 /ws/scripts/frontiere/attente_bras.py 120 > $SORTIE_CONT/${tag}_bras.log 2>&1 || true
        sleep 2

        python3 /ws/clawbot_sim/scripts/preparer_transport_sim.py --armer-base \
            > $SORTIE_CONT/${tag}_prep.json 2>&1 || {
            echo '{\"id\":\"$tag\",\"ok\":false,\"motif\":\"preparation_echec\"}' > $SORTIE_CONT/${tag}.json
            kill -INT \$nav 2>/dev/null || true; sleep 2; pkill -f '[i]gn gazebo' 2>/dev/null || true
            exit 1
        }

        timeout 360 ros2 launch clawbot_sim perception.launch.py repere_fixe:=odom \
            modele:=\$CLAWBOT_YOLOE_MODELE encodeur:=\$CLAWBOT_YOLOE_ENCODEUR \
            > $SORTIE_CONT/${tag}_perc.log 2>&1 &
        perc=\$!
        sleep 8

        python3 /ws/clawbot_sim/scripts/scenario_attraper_balle.py \
            --config $CONFIG_CONT --type $type_e --index $idx --sortie $SORTIE_CONT/${tag}.json
        rc=\$?

        kill -INT \$perc \$nav 2>/dev/null || true
        sleep 3
        pkill -f '[i]gn gazebo' 2>/dev/null || true
        exit \$rc
    " || true
}

for idx in $(seq 0 9); do
    lancer_un_essai nominal "$idx" "nominal_$((idx + 1))"
done
for idx in 0 1; do
    lancer_un_essai negatif "$idx" "negatif_$((idx + 1))"
done

python3 - "$SORTIE_HOTE" << 'PYAGG'
import json, pathlib, sys
d = pathlib.Path(sys.argv[1])
noms, negs = [], []
for i in range(1, 11):
    p = d / f"nominal_{i}.json"
    noms.append(json.loads(p.read_text()) if p.is_file() else {"id": i, "ok": False, "motif": "pas de mesure"})
for i in range(1, 3):
    p = d / f"negatif_{i}.json"
    negs.append(json.loads(p.read_text()) if p.is_file() else {"id": i, "ok": False, "motif": "pas de mesure"})
ok_nom = sum(1 for e in noms if e.get("ok"))
ok_neg = sum(1 for e in negs if e.get("ok"))
contrad = sum(1 for e in noms if e.get("contradiction_juges"))
conforme = (ok_nom >= 8 and ok_neg == 2 and contrad == 0)
bilan = {
    "nominaux_ok": ok_nom, "nominaux_total": 10, "critere_nominaux": 8,
    "negatifs_ok": ok_neg, "negatifs_total": 2, "critere_negatifs": 2,
    "contradictions_juges": contrad, "conforme": conforme,
    "nominaux": noms, "negatifs": negs,
}
(d / "bilan_e2e.json").write_text(json.dumps(bilan, indent=1, ensure_ascii=False))
print(f"=== BILAN E2E : nominaux {ok_nom}/10 (critere >=8) | negatifs {ok_neg}/2 (critere 2/2) | contradictions {contrad} | conforme={conforme} ===")
sys.exit(0 if conforme else 1)
PYAGG
