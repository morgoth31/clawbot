#!/bin/bash
# mesure_arret_support.sh — Étape 4, première mesure :
# Base armée, avance vers le support de 12 cm avec move_relative à 0,10 m/s, 3 fois.
# Relève la distance Gazebo entre le centre du robot et le bord avant du support (x=1,50 m),
# ainsi que la distance à la balle (x=1,56 m).
set -euo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${CLAWBOT_IMAGE_SIM:-clawbot/lab-desktop:humble-carto}
JETON_SIM=${JETON_SIM:-/tmp/clawbot_sim_jeton}
SORTIE_HOTE=${1:-$RACINE/docs/preuves/2027-01-02-saisie/etape4-approche}
mkdir -p "$SORTIE_HOTE"
REL_SORTIE=${SORTIE_HOTE#"$RACINE"/}
SORTIE_CONT="/ws/$REL_SORTIE"

if [ ! -s "$JETON_SIM" ]; then
    echo "jeton absent : $JETON_SIM" >&2
    exit 1
fi

nom="clawbot-mesure-support-$$"
trap 'docker stop '"$nom"' >/dev/null 2>&1 || true' EXIT

docker run --rm --name "$nom" --network host --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e ROS_DOMAIN_ID=30 -e ROS_LOCALHOST_ONLY=1 \
    -e NVIDIA_DRIVER_CAPABILITIES=all \
    -e CLAWBOT_HEADLESS_RENDERING=true -e EGL_PLATFORM=surfaceless \
    -v /usr/share/glvnd/egl_vendor.d/10_nvidia.json:/usr/share/glvnd/egl_vendor.d/10_nvidia.json:ro \
    -v "$JETON_SIM:$JETON_SIM:ro" \
    -v "$RACINE":/ws -w /ws --entrypoint bash "$IMAGE" -lc "
set -eo pipefail
source /opt/ros/humble/setup.bash
colcon build --build-base /tmp/b --install-base /tmp/i > /tmp/b.log 2>&1 || { tail -20 /tmp/b.log; exit 1; }
source /tmp/i/setup.bash
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

python3 - << 'PYMES' | tee $SORTIE_CONT/mesure_arret_support.json
import json, re, subprocess, time, rclpy
from rclpy.action import ActionClient
from clawbot_interfaces.action import ExecuteSkill

X_BORD = 1.50
X_BALLE = 1.56
_NUM = r'(-?[\d.]+(?:e-?\d+)?)'

def pose_gz(nom='clawbot'):
    for _ in range(3):
        out = subprocess.run(['ign', 'model', '-m', nom, '-p'], capture_output=True, text=True, timeout=15).stdout
        v = re.findall(rf'\[{_NUM} {_NUM} {_NUM}\]', out)
        if len(v) >= 2:
            return float(v[0][0]), float(v[0][1]), float(v[1][2])
        time.sleep(0.2)
    return None

def lancer_sim(essai):
    p = subprocess.Popen(
        ['ros2', 'launch', 'clawbot_sim', 'sim.launch.py', 'headless:=true',
         'monde:=mission_saisie.sdf', 'pose_initiale:=transport',
         f'jeton_operateur:=$JETON_SIM'],
        stdout=open(f'$SORTIE_CONT/support_sim_{essai}.log', 'w'),
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    for _ in range(30):
        time.sleep(2)
        r = subprocess.run(['python3', '/ws/clawbot_sim/scripts/attente_odom.py', '5', '/odom'],
                           capture_output=True)
        if r.returncode == 0:
            break
    prep = subprocess.run(
        ['python3', '/ws/clawbot_sim/scripts/preparer_transport_sim.py', '--armer-base'],
        capture_output=True, text=True,
    )
    return p, prep.returncode == 0

def arreter_sim(p):
    import os, signal
    try:
        os.killpg(p.pid, signal.SIGINT)
    except ProcessLookupError:
        pass
    try:
        p.wait(timeout=8)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    subprocess.run(['pkill', '-f', '[i]gn gazebo'], capture_output=True)
    time.sleep(3)

rclpy.init()
resultats = []
for essai in (1, 2, 3):
    sim, ok = lancer_sim(essai)
    try:
        if not ok:
            resultats.append({'essai': essai, 'ok': False, 'motif': 'preparation'})
            continue
        n = rclpy.create_node(f'mesure_support_{essai}')
        cli = ActionClient(n, ExecuteSkill, '/clawbot/execute_skill')
        cli.wait_for_server(timeout_sec=20.0)
        g = ExecuteSkill.Goal()
        g.skill = 'move_relative'
        g.params_json = json.dumps({'dx_m': 1.50, 'dy_m': 0.0, 'max_speed_mps': 0.10})
        g.timeout_s = 30.0
        envoi = cli.send_goal_async(g)
        t0 = time.monotonic()
        while not envoi.done() and time.monotonic() - t0 < 10.0:
            rclpy.spin_once(n, timeout_sec=0.05)
        res_f = envoi.result().get_result_async()
        while not res_f.done() and time.monotonic() - t0 < 35.0:
            rclpy.spin_once(n, timeout_sec=0.05)
        r = res_f.result().result if res_f.done() else None
        time.sleep(1.0)
        pr = pose_gz('clawbot')
        pb = pose_gz('balle_rouge')
        dist_bord = round(X_BORD - pr[0], 4) if pr else None
        dist_balle = round((pb[0] if pb else X_BALLE) - pr[0], 4) if pr else None
        resultats.append({
            'essai': essai,
            'outcome': getattr(r, 'outcome', None),
            'code': getattr(r, 'error_code', ''),
            'message': getattr(r, 'message', ''),
            'robot_x': round(pr[0], 4) if pr else None,
            'balle_x': round(pb[0], 4) if pb else None,
            'dist_bord_m': dist_bord,
            'dist_balle_m': dist_balle,
            'dans_zone_saisie': (0.28 <= dist_balle <= 0.40) if dist_balle is not None else False,
        })
        n.destroy_node()
    finally:
        arreter_sim(sim)

bilan = {
    'essais': resultats,
    'tous_dans_zone_028_040': all(e.get('dans_zone_saisie') for e in resultats),
}
print(json.dumps(bilan, ensure_ascii=False, indent=2))
rclpy.shutdown()
PYMES
"
