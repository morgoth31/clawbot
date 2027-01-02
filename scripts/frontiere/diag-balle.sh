#!/bin/bash
# diag-balle.sh — pourquoi la balle n'apparaît pas dans ./clawbot pince ?
# Lance le même monde que la commande pince, puis tente une création et lit la pose, en
# gardant cette fois le message d'erreur de `ros_gz_sim create` (la commande le perd).
set -o pipefail
source /opt/ros/humble/setup.bash >/dev/null 2>&1
[ -f /tmp/i/setup.bash ] && source /tmp/i/setup.bash >/dev/null 2>&1
cd /ws || exit 1
export ROS_DOMAIN_ID=30 ROS_LOCALHOST_ONLY=1

timeout 900 ros2 launch clawbot_sim sim.launch.py monde:=pince.sdf headless:=true \
    autorite:=etat odometrie:=ekf jeton_operateur:=/tmp/clawbot_sim_jeton \
    > /tmp/diag-sim.log 2>&1 &
sim=$!
for i in $(seq 1 40); do
    sleep 6
    python3 /ws/scripts/frontiere/pret.py >/dev/null 2>&1 && { echo "chaine prete apres $((i * 6)) s"; break; }
done

echo "--- services de creation"
ign service -l 2>&1 | grep -i create | head -5
ros2 service list 2>/dev/null | grep -i "world.*create" | head -5

cat > /tmp/balle.sdf <<'SDF'
<?xml version="1.0"?><sdf version="1.8"><model name="balle"><link name="lien">
<inertial><mass>0.03</mass><inertia><ixx>1e-5</ixx><iyy>1e-5</iyy><izz>1e-5</izz></inertia></inertial>
<collision name="c"><geometry><sphere><radius>0.02</radius></sphere></geometry></collision>
<visual name="v"><geometry><sphere><radius>0.02</radius></sphere></geometry></visual>
</link></model></sdf>
SDF

echo "--- ros_gz_sim create (sortie complete)"
timeout 60 ros2 run ros_gz_sim create -world pince -name balle -file /tmp/balle.sdf \
    -x 0.33 -y 0.0 -z 0.141 2>&1 | tail -5
sleep 3
echo "--- ign model -m balle -p"
timeout 30 ign model -m balle -p 2>&1 | tail -3
echo "--- modele present ?"
ign model --list 2>&1 | grep -i balle | head -3

kill -INT $sim 2>/dev/null
sleep 3
pkill -f "ign gazebo" 2>/dev/null
echo "=== fin du diagnostic ==="
