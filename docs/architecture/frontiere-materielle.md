# Frontière matérielle commune — simulation, HIL, robot

Ce document est un **contrat**, pas une description. Il dit ce que les trois modes doivent
exposer à l'identique, et il est vérifié par `tests/test_contrat_materiel.py`, qui lit ce
fichier et le confronte au code et, quand un graphe ROS vit, aux éditeurs réellement présents.

Règle unique, dont tout le reste découle : **une capacité n'existe que si elle est atteignable
par le même chemin dans les trois modes.** Un sujet qui n'existe qu'en simulation est une
illusion de simulation ; un sujet qui n'existe que sur le robot est une protection absente du
banc. Les deux cas sont des défauts.

## 1. Les deux sorties

Ce sont les seules choses qui peuvent faire bouger quelque chose. Il y a exactement **un
éditeur** par sortie, dans chaque mode, et ce n'est pas négociable.

| Sujet | Type | Unité | Repère | Cadence | QoS | Éditeur unique | Destinataire |
|---|---|---|---|---|---|---|---|
| `/cmd_vel_safe` | `geometry_msgs/Twist` | m·s⁻¹, rad·s⁻¹ | `base_link`, plan | 50 Hz (tick 20 ms) | défaut, *volatile* | `reflex_translation` (S1) | roues : pont Gazebo en sim, MCU en HIL et robot |
| `/arm/servo_cmd_safe` | `std_msgs/Int32MultiArray` `[servo 1-6, angle]`, un servo par message | degrés servo | — | à l'événement, ≤ 10 Hz | défaut, *volatile* | `arm_guard` | servos : `servos_simules` en sim, MCU en HIL et robot |

Aucun autre nœud ne crée d'éditeur sur ces deux sujets. C'est la règle que
`tests/test_unites_coherentes.py` vérifie déjà pour `/cmd_vel_safe`, et le contrat l'étend au
bras.

### La chaîne du bras, identique dans les trois modes

    MoveIt / mission
        -> action arm_controller/follow_joint_trajectory
        -> arm_trajectory_server          (radians -> degrés servo, servo_mapping.py)
        -> /arm/servo_cmd_req             (std_msgs/Int32MultiArray, degrés)
        -> arm_guard                      (exige /safety/state frais, refuse si hold ou base non tenue)
        -> /arm/servo_cmd_safe
        -> servos_simules (sim)  |  MCU (HIL, robot)
        -> /arm/servo_angles              (mesure, degrés)

La manette publie sur `/arm/servo_cmd_req`, **la même entrée** que le contrôleur : le garde
reste sur le chemin quel que soit l'émetteur, et il n'existe pas de chemin qui contourne S1.

En simulation, `servos_simules` reçoit `/arm/servo_cmd_safe`, convertit les degrés en radians
par `servo_mapping.py` — la même source que `arm_trajectory_server`, donc aucune conversion
recopiée — et commande Gazebo par les contrôleurs `bras_controller` et `pince_controller`.
Les angles mesurés remontent par `capteurs_factices` sur `/arm/servo_angles`, depuis les
positions articulaires réellement simulées.

## 2. Les entrées

Toutes sont des **mesures**. Aucune n'est une consigne, et aucune ne se déduit de ce que le
nœud de sûreté a demandé.

| Sujet | Type | Unité | Repère | Cadence | QoS | Éditeur unique |
|---|---|---|---|---|---|---|
| `/scan` | `sensor_msgs/LaserScan` | m, rad | `laser_link` | 10 Hz | `qos_profile_sensor_data` (BEST_EFFORT) | `scan_cadre` (sim) / pilote LiDAR |
| `/odom_raw` | `nav_msgs/Odometry` | m, m·s⁻¹ | `odom` → `base_footprint` | 20 Hz | défaut | `base_driver` (robot, HIL) / pont Gazebo (sim) |
| `/imu/data_raw` | `sensor_msgs/Imu` | m·s⁻², rad·s⁻¹ | `imu_link` | 10 Hz (`imu_rate_hz`) | `qos_profile_sensor_data` | `base_driver` / `scan_cadre` (sim) |
| `/voltage` | `std_msgs/Float32` | V | — | 10 Hz | défaut | `base_driver` / `materiel_factice` |
| `/arm/servo_angles` | `std_msgs/Int32MultiArray` | degrés servo | — | 10 Hz | défaut | `capteurs_factices` (sim) / `base_driver` (robot) |
| `/camera/color/image_raw` | `sensor_msgs/Image` | — | `astra_optical_frame` | 15 Hz | `qos_profile_sensor_data` | pont Gazebo / pilote caméra |
| `/camera/color/camera_info` | `sensor_msgs/CameraInfo` | px | `astra_optical_frame` | idem image | `qos_profile_sensor_data` | idem |
| `/camera/depth/image_raw` | `sensor_msgs/Image` (32FC1, m) | m | `astra_optical_frame` | 15 Hz | `qos_profile_sensor_data` | pont Gazebo / pilote caméra |
| `/camera/depth/camera_info` | `sensor_msgs/CameraInfo` | px | `astra_optical_frame` | idem | `qos_profile_sensor_data` | idem |
| `/wrist_camera/image_raw` | `sensor_msgs/Image` | — | `wrist_camera_optical_frame` | 15 Hz | `qos_profile_sensor_data` | pont Gazebo / pilote caméra |
| `/wrist_camera/camera_info` | `sensor_msgs/CameraInfo` | px | `wrist_camera_optical_frame` | idem | `qos_profile_sensor_data` | idem |

### Pourquoi chacune

- `/scan` : le cône frontal de S1, le coût des frontières, l'occupation de la carte. Sans
  elle, S1 ne peut pas décider et SLAM n'a rien à cartographier.
- `/odom_raw` et `/imu/data_raw` : les deux seules entrées de l'EKF. L'odométrie seule dérive
  en lacet sur une base mecanum, l'IMU seule dérive en position : la fusion est ce qui donne
  une pose utilisable, et c'est la même fusion dans les trois modes.
- `/voltage` : la coupure basse tension est une protection réelle du robot ; en simulation,
  `materiel_factice` publie une valeur dans la plage saine, ce qui vérifie le chemin sans
  prétendre simuler une batterie.
- `/arm/servo_angles` : la seule mesure de la position du bras. C'est elle qui décide si le
  bras est en transport, donc si la base peut bouger, et elle qui autorise `arm_guard`.
- Les cinq flux de caméra : la localisation de la balle, la saisie et le contrôle du
  déplacement du bras. `camera_info` est indispensable — sans intrinsèques, une position 3D
  est fausse d'un facteur deux (défaut corrigé le 2027-01-01, cf. `docs/PLAN.md`).
- `/joy` n'est **pas** une entrée du contrat : personne ne la consomme dans la chaîne de
  sûreté. La manette n'entre que par `/teleop/deadman` (bouton tenu) et `/arm/servo_cmd_req`.

## 3. Odométrie et TF : un seul arbre, le même partout

    /odom_raw + /imu/data_raw  ->  ekf_filter_node (robot_localization, config/ekf.yaml)
                               ->  /odom  +  TF odom -> base_footprint
    robot_state_publisher      ->  TF base_footprint -> base_link -> {laser, imu, caméras, bras}
    slam_toolbox               ->  TF map -> odom   (un seul éditeur, mode cartographie)

`tf_odom` **ne publie plus** `odom -> base_footprint` : il doublait l'EKF, et deux écrivains
du même lien donnent deux arbres TF déconnectés. `sim.launch.py` ne le lance plus du tout ; le
mode `factice` publie sa TF par `materiel_factice`, qui tient lieu de backend et n'est pas un
HIL.

`base_link_frame` vaut `base_footprint`, pas `base_link` : l'URDF déclare déjà
`base_footprint -> base_link`, et cette chaîne est celle du robot.

## 4. Ce qui diffère encore, et qui est assumé

Il faut le dire plutôt que de le laisser croire :

- **L'odométrie de simulation est une vérité de terrain.** Le plugin Gazebo compte des roues
  simulées, sans glissement ni bruit de quantification ; `/odom_raw` du robot, lui, dérive.
  Le contrat garantit les mêmes sujets, types et cadences, pas la même physique. Un écart
  mesuré en simulation n'est donc pas une prédiction de l'écart sur le robot.
- **`materiel_factice` n'est pas un HIL.** Il tient la place de Gazebo en parlant ROS
  directement, sans aucune frontière matérielle. C'est le mode `factice`, et il ne doit plus
  s'appeler HIL.
- **Le temps.** En sim et en HIL, `use_sim_time` suit `/clock` ; sur le robot, l'horloge est
  système. Les cadences du contrat sont tenues dans les trois cas, mais les délais mesurés en
  simulation ne valent pas pour le robot.

## 5. Vérification exécutable

`tests/test_contrat_materiel.py` vérifie trois choses :

1. **Statique** : chaque sujet du tableau a exactement un éditeur déclaré dans le code, et le
   type déclaré correspond au type du tableau ; les sujets de sortie n'ont aucun éditeur
   hors de la chaîne autorisée. Ce contrôle tourne partout, sans ROS.
2. **Graphe vivant**, si `ROS_DOMAIN_ID` est défini et qu'un graphe répond : les sujets
   existent, leurs types correspondent, et `ros2 topic info -v` ne montre qu'un éditeur par
   sujet de sortie.
3. **Cadence** : quand un graphe vit, `/cmd_vel_safe` est échantillonné 2 s et sa cadence est
   comparée à 50 Hz ± 20 %.

Lancement, dans les trois modes :

    ROS_DOMAIN_ID=30 ./clawbot test contrat          # station, simulation
    ROS_DOMAIN_ID=30 ./clawbot test contrat --hil    # Jetson, conteneur HIL
    ROS_DOMAIN_ID=28 ./clawbot test contrat --robot  # robot, lecture seule

Sans graphe, seuls les contrôles statiques s'exécutent, et le test le dit au lieu de passer
silencieusement.

## 6. Contrôle final du geste — proposition, **non appliquée**

`arm_trajectory_server` publie les consignes de servo puis rend `SUCCEEDED` dès que la
trajectoire est écoulée, **sans jamais comparer ce qui est mesuré à ce qui est demandé**. C'est
ce qui a rendu silencieuse la panne de `servos_simules` : deux rejeux ont conclu « geste
exécuté » alors qu'aucun servo n'avait bougé.

Proposition, à appliquer quand l'opérateur l'aura validée :

1. À la fin du mouvement, lire `/arm/servo_angles` (degrés entiers, un servo par message) et le
   comparer, servo par servo, à l'angle demandé converti par `servo_mapping.to_servo_deg()`.
2. **Tolérance : ±2°.** Elle n'est pas arbitraire : le message porte des degrés entiers, donc
   la quantification vaut 0,5° ; la campagne B.10 a mesuré un écart final inférieur à 0,02 rad
   (1,15°) sur quatre buts. 2° couvre la quantification et l'écart déjà constaté, sans
   absorber un servo qui n'a pas bougé.
3. **Échec explicite** au-delà : rendre `ABORTED` avec, pour chaque articulation, l'angle
   demandé, l'angle mesuré et l'écart. Un geste non exécuté doit être un échec, pas un succès
   silencieux.
4. **Servo 4 du robot** : sa mesure est invalide (il renvoie −5°, il est dans `passive_joints`).
   Il est donc **exclu de la comparaison**, et le résultat le dit — « 5 axes sur 6 vérifiés,
   servo 4 non mesurable » — au lieu de laisser croire à une vérification complète. En
   simulation, le servo 4 mesure normalement : le contrôle y porte sur 6 axes.
