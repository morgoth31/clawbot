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
Reste      : la base ne roule pas sous Gazebo (`gz_ros2_control` absent de l'image) ; défauts §4 encore
             présents : 1 (obstacle annule tout), 2 (cône ±20°), 3 (distance depuis le LiDAR), 4 (arrêt par
             rampe), 8 (manette en priorité 10, sous Nav2) ; 7 non traité (aucun service pilote dans le
             dépôt). Déjà corrigés dans la candidate : 5 (inclinaison par accéléromètre) et 6 (cone vide
             → `INVALID`, plus de valeur périmée).
Ensuite    : étape 1 — le nœud C++ `s1_reflexes`, un défaut à la fois, avec un test qui échoue d'abord.
