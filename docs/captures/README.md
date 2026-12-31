# Dossier de captures comparatives

## Livrées

| Fichier | Contenu | Configuration articulaire | Comment obtenue |
|---|---|---|---|
| `gazebo_pose_nulle.png` | Gazebo (monde `pince.sdf`), robot complet | toutes articulations à **0** | `DISPLAY=:1 xwd -id 0x2800010` — fenêtre **client** `ign-gazebo-gui` |
| `rviz_pose_nulle.png` | RViz (`rviz/clawbot.rviz`), même configuration | toutes articulations à **0** | `DISPLAY=:1 xwd -id 0x3400014` — fenêtre **client** `rviz2` |

Vérification : luminance moyenne 118,2 et 124,2 sur 255 — images ni noires ni vides. Les deux
montrent le même état articulaire, donc la comparaison demandée (châssis, bras, pince,
proportions) est possible. Elles ne partagent pas le même point de vue : Gazebo suit la
caméra déclarée dans `<gui>` du monde, RViz son contrôleur de vue.

## Le piège qui a coûté une première tentative

Sous GNOME/Mutter, `xwininfo -root -tree` liste **deux** entrées par application :

```
0x6000da "Gazebo": ("mutter-x11-frames" "mutter-x11-frames")  1228x1066
   0x2800010 "Gazebo": ("ign-gazebo-gui" "Gazebo GUI")        1200x1000   <-- la vraie
```

Capturer `0x6000da` (cadre de composition) rend une image **noire et figée** : md5 identique
avant et après une trajectoire `SUCCEEDED`, luminance 16/255. Capturer le client `0x2800010`
donne l'image réelle. Idem pour RViz : `0x3400014` (client `rviz2`), pas le cadre parent.
`ffmpeg -f x11grab -i :1` a également rendu du noir sur cet hôte : viser les fenêtres client.

## Non obtenues

- **Bras déployé de côté** (pose 0,30 ; −0,55 ; 0,85 rad, `grip_joint = 0,03`) : les `spawner`
  de contrôleurs n'ont pas abouti (blocage sur `controller_manager`, 400 s, puis
  `rcl node's context is invalid`), donc le bras est resté à zéro. Reprendre en chargeant
  d'abord les contrôleurs, puis en capturant.
- **Affichage des collisions dans Gazebo** : action de menu (`View → Collisions`) ;
  `xdotool` et `wmctrl` ne sont pas installés sur castel-server, donc non automatisable ici.
  La géométrie de collision reste documentée par le SDF (primitives uniquement).
- **Photographies du robot** : aucune dans le dépôt.

## Reproduire

```bash
cd /home/omar/ws-sim
docker run -d --name capt --network host --ipc=host --gpus all --user 1000:1000 \
  -e HOME=/tmp -e ROS_DOMAIN_ID=44 -e ROS_LOCALHOST_ONLY=1 -e DISPLAY=:1 \
  -e QT_X11_NO_MITSHM=1 -e LIBGL_ALWAYS_SOFTWARE=1 -v /home/omar/ws-sim:/ws \
  -v /tmp/.X11-unix:/tmp/.X11-unix -v /tmp/clawbot_sim_jeton:/tmp/clawbot_sim_jeton:ro -w /ws \
  --entrypoint bash clawbot/lab-desktop:humble -lc \
  'source /opt/ros/humble/setup.bash; source install/setup.bash; exec ros2 launch clawbot_sim sim.launch.py monde:=pince.sdf headless:=false rviz:=true jeton_operateur:=/tmp/clawbot_sim_jeton'

# ~2 min plus tard : repérer les fenêtres CLIENT (pas les cadres Mutter)
DISPLAY=:1 xwininfo -root -tree | grep -E 'ign-gazebo-gui|rviz2'

DISPLAY=:1 xwd -id <id_client_gazebo> -silent > g.xwd && ffmpeg -y -i g.xwd g.png
DISPLAY=:1 xwd -id <id_client_rviz>   -silent > r.xwd && ffmpeg -y -i r.xwd r.png
```

## Ce que les fichiers disent, au-delà des images

`urdf/clawbot_x3plus.urdf` porte 34 références de maillages STL ; `clawbot_sim/models/clawbot/model.sdf`
porte 25 géométries primitives et aucun maillage. Voir §4 et §6 de
`CLAWBOT_ETAT_TECHNIQUE_V3.md`.
