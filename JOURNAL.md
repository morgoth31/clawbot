# Journal

## 2026-12-30 — étape 0 : dégeler le dépôt

Fait       : `main` repart de `89addf8` + L10/L19 (M1/M2 et L17 exclus) ; 62 branches du serveur et du
             Jetson archivées sous `archive-v2/*` et publiées ; 570 fichiers Yahboom/`pkg_*` déplacés dans
             la branche `archive` (`yahboomcar_description` conservé) ; `clawbot sim` et `clawbot test`
             existent ; 17 tickets du §11 fermés.
Preuve     : clone neuf de `github.com/morgoth31/clawbot` → `clawbot test` compile 20 paquets ;
             `clawbot sim` démarre Gazebo Fortress + `robot_state_publisher`, 0 erreur au journal, et
             `/clock`, `/robot_description`, `/tf`, `/joint_states` sont publiés (domaine 30).
             4 paquets hérités gardent des échecs de test antérieurs à la fusion
             (`clawbot_hardware_interface` lint, `laserscan_to_point_pulisher`, `ros2_llm_bridge`,
             `yahboomcar_description`) : `clawbot test` sort donc en code 2.
Commit     : voir `main` publié sur `github.com/morgoth31/clawbot`.
Reste      : défauts §4 encore présents : 1 (obstacle annule tout), 2 (cône ±20°), 3 (distance depuis le
             LiDAR), 4 (arrêt par rampe), 8 (manette en priorité 10, sous Nav2) ; 7 non traité (aucun
             service pilote dans le dépôt). Déjà corrigés : 5 (inclinaison par accéléromètre) et 6 (cône
             vide → `INVALID`, plus de valeur périmée).
Ensuite    : étape 1 — le nœud C++ `s1_reflexes`, un défaut à la fois, avec un test qui échoue d'abord.

## 2026-12-30 — étape 1a : les nœuds et le pont fonctionnent sous Gazebo

Fait       : le robot roule dans Gazebo et toute la chaîne du robot est branchée dessus :
             `skill_server` → `/cmd_vel/skill` → S1 → `/cmd_vel_safe` → pont → roues simulées →
             `/odom` → mesure. Modèle `clawbot_sim/models/clawbot` (base mécanum, LiDAR 360° à 10 Hz,
             IMU 50 Hz), monde avec ses systèmes déclarés, pont `ros_gz_bridge` en sens uniques,
             `clawbot sim` et `clawbot sil`.
Preuve     : `clawbot sil --dx 0.30` → PBIT `READY_DISARMED`, armement `ARMED_AUTONOMOUS`,
             goal SUCCEEDED « arrivé à 0.280 m », mesure indépendante sur `/odom` **0.280 m**
             (56 échantillons), écart **−6,7 %**, verdict OK. `/scan` 10 Hz, `/odom` 20 Hz, `/imu/data_raw`
             50 Hz, `/joint_states` 20 Hz.
Commit     : branche `sim-noeuds`, fusionnée dans `main`.
Reste      : le bras n'existe pas dans le modèle physique (angles de repos simulés) ; l'odométrie de
             Gazebo est une vérité terrain, pas un comptage de roues ; la caméra Astra n'est pas branchée ;
             `gz_ros2_control` absent (la base est pilotée par le plugin mécanum, pas par ros2_control).
Ensuite    : étape 1b — les réflexes de S1 en C++, en commençant par le défaut 1.
