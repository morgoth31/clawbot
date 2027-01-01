# CLAWBOT — État technique V3 (planification de la suite)

> **BANDEAU — document partiellement périmé, validé au commit `5c1e9b8` du 2026-12-31.**
> Revu le 2027-01-01 depuis `11afc64` : les sections **1, 4, 6, 8 et 9** ont été confrontées au
> code et corrigées ci-dessous, les corrections portent la mention **[corrigé 2027-01-01]**.
> Les sections **2, 3, 5, 7 et 10** n'ont pas été revérifiées : leurs mesures datent du
> 2026-12-31 sur `5c1e9b8` et n'ont pas été rejouées. Ne pas s'en servir comme état courant.
> L'état du jour est dans [`docs/ETAT-PROJET.md`](docs/ETAT-PROJET.md) ; le plan et la prochaine
> tâche dans [`docs/PLAN.md`](docs/PLAN.md).

**Date** : 2026-12-31, Europe/Paris
**Dépôt** : `git@github.com:morgoth31/clawbot.git`, branche `main`
**Périmètre** : état des lieux ciblé, pas un nouvel audit. Toute affirmation est rattachée
soit à un fichier du dépôt, soit à une mesure faite aujourd'hui sur la pile réelle.
**Ce qui n'a pas été fait, volontairement** : aucune modification d'architecture, aucun
mouvement physique, aucun nouvel outil de supervision, aucune réécriture de manifeste.

**Convention de provenance** : `[S]` = source dans le dépôt (chemin + ligne cités),
`[M]` = mesuré aujourd'hui (commande et résultat cités), `[I]` = **inconnu / non démontré**.

---

## 1. Version actuelle

### Commit et arbre

| Élément | Valeur | Preuve |
|---|---|---|
| Dernier commit `main` | `5c1e9b8` — *fix(navigation): cause de l'abandon mesurée, progression et approche recalculées* **[corrigé 2027-01-01]** : `main` publié = `8d50b83`, `main` local = `89addf8` (3 commits non poussés) | `[M]` `git ls-remote github main` |
| État | propre, sauf `docs/captures/` (nouveau, ce dossier) | `[M]` `git status --short` |
| Publication | **non poussé** sur GitHub (demande de publication non formulée) | `[M]` |
| Point de départ demandé | `5167b1a` | — |

### Développements depuis `5167b1a`

| Commit | Contenu | Fichiers |
|---|---|---|
| `e338386` | Script de démo Gazebo+RViz piloté par MCP ; correctifs du serveur MCP (transport `streamable-http`, en-tête client) | `clawbot`, `clawbot_mcp/clawbot_mcp/serveur.py`, `clawbot_sim/scripts/demo_taches.py` |
| `5c1e9b8` | Diagnostic de l'abandon près du but ; `PoseProgressChecker` ; géométrie d'approche (9 tests) ; verdicts `NAVIGATION`/`PORTEE` ; `goal()` juge sur le statut d'action | `clawbot_sim/config/nav2.yaml`, `clawbot_sim/clawbot_sim/approche.py`, `clawbot_sim/scripts/{diagnostic_approche,scenario_mission}.py`, `clawbot_sim/test/test_approche.py`, `clawbot_sim/worlds/balle_surelevee.sdf` |

`git diff --stat 5167b1a..HEAD` : 9 fichiers, +1063 / −21.

### Dernière démonstration : commande et configuration réelles

Commande effectivement lancée : `./clawbot demo --direct` (journal `/tmp/demo10.log`),
précédée de `./clawbot demo` (journal `/tmp/demo9.log`). `[M]`

| Élément | Valeur réelle |
|---|---|
| Image simulation | `clawbot/lab-desktop:humble` |
| Image du serveur MCP | `clawbot/ci:humble` (**`mcp` absent de l'image de simulation**) |
| Conteneurs | 2 (`clawbot-demo-sim-*`, `clawbot-demo-mcp-*`), `--network host --ipc=host --gpus all` |
| Domaine ROS | 30, `ROS_LOCALHOST_ONLY=1` |
| Monde | `piece.sdf` (salle 6×6 m) |
| Fenêtres | `DISPLAY=:1`, `LIBGL_ALWAYS_SOFTWARE=1` |
| Repli | si la pile en fenêtre ne publie pas `/odom` en 150 s → relance `headless:=true` + RViz |
| Jeton opérateur | `/tmp/clawbot_sim_jeton` (24 octets) |

### Fonctionnalités réellement démontrées dans cette démonstration

| Démonstration | Résultat mesuré | Statut |
|---|---|---|
| Pile complète démarrée, `/odom` publié | oui (garde `attente_odom.py`) | démontré |
| Armement S1 (PBIT + armement autonome) | `ARMED_AUTONOMOUS`, `reason: OK` | démontré |
| Serveur MCP en HTTP + jeton | 12 outils listés, client connecté | démontré |
| Tâches par MCP (`start_skill`) | 4 refus en 2,0 s — `service /clawbot/capabilities/list muet` | **échoué, mesuré** |
| Chemin direct (`--direct`), serveur de skills | `move_relative` 0,30 m → **0,281 m** mesurés ; rotation 90° → **verdict OK** | démontré |
| Fenêtres à l'écran | un lancement a montré Gazebo sans RViz, l'autre RViz sans Gazebo | **partiel** |
| Capture d'écran des fenêtres | framebuffer noir et figé (voir §5) | **impossible ici** |

**Ce qui existe dans le code mais n'a pas été exécuté dans la démonstration** : Nav2, SLAM,
exploration, RTAB-Map, YOLO, MoveIt, MCP sur le Jetson, Honcho/RAG/dreaming. Ne pas les
compter comme démontrés.

---

## 2. Architecture réellement exécutée

### Schéma (état constaté, pas cible)

```mermaid
flowchart TB
  subgraph CASTEL["castel-server — ce qui tourne réellement aujourd'hui"]
    subgraph HERMES["Processus hôte : Hermes (profil default, deepseek-v4.1-flash:cloud)"]
      H1["Boucle agent<br/>terminal / fichiers"]
      H2["Client MCP configuré<br/>http://192.168.1.47:8090/mcp"]
    end

    subgraph C_SIM["Conteneur clawbot/lab-desktop:humble (domaine 30)"]
      GZ["ign gazebo -s -r<br/>+ gz_ros2_control"]
      BR["ros_gz_bridge"]
      RSP["robot_state_publisher<br/>(URDF clawbot_x3plus)"]
      ARB["safety_arbitrator"]
      REF["reflex_translation (C++)"]
      SK["skill_server"]
      EXE["mission_executive<br/>(non lancé en sim)"]
      CAP["gestionnaire de capacités<br/>(non lancé en sim)"]
      SLAM["slam_toolbox"]
      NAV["controller_server / planner_server<br/>bt_navigator / behavior_server"]
      PER["perception_balle"]
      SCN["scan_cadre / tf_odom"]
      RV["rviz2 (option)"]
    end

    subgraph C_MCP["Conteneur clawbot/ci:humble (domaine 30)"]
      MCP["ros2 run clawbot_mcp server<br/>--transport http --port 8765"]
    end
  end

  subgraph JETSON["Jetson Orin NX 'yahboom' 192.168.1.47 — domaine 28 (production)"]
    J1["ros2-driver-node (base+servos)"]
    J2["clawbot-lidar / wrist-camera / ekf"]
    J3["director (S1) / safety-arbitrator / sentinel"]
    J4["skill-server / mission-executive<br/>capability-manager"]
    J5["slam / health-monitor / joy-teleop"]
    J6["ros2-llm-bridge-cpp + api_server :8000"]
    J7["clawbot-mcp-http :8090<br/>INACTIF + DISABLED"]
  end

  H1 -->|"aucun lien actif"| MCP
  H2 -.->|"connexion refusée"| J7
  MCP -->|"actions /clawbot/*"| SK
  SK --> REF
  REF -->|"/cmd_vel_safe"| BR
  ARB --> REF
  BR <-->|"/odom /scan /cmd_vel_safe"| GZ
  RSP --> RV
  NAV -->|"/cmd_vel/nav"| REF
  SLAM --> NAV
  SCN --> SLAM
  PER --> SK
  GZ -.->|"aucun lien : domaines 28 ≠ 30"| JETSON
```

### Emplacement et état de chaque composant

| Composant | Machine | Forme d'exécution | Actif ? | Principaux topics / services / actions | État |
|---|---|---|---|---|---|
| Hermes | castel-server | processus natif | oui | outils terminal/fichiers ; client MCP `clawbot` | **opérationnel hors simulation** |
| LLM | distant (ollama-cloud) | API | oui | `deepseek-v4.1-flash:cloud`, repli `glm-5.2` | opérationnel |
| Bridge MCP (serveur) | castel-server, conteneur `clawbot/ci` | processus | **non en démonstration courante** | `:8765/mcp`, 12 outils | partiel : nécessite un second conteneur |
| Ancien bridge LLM (`ros2_llm_bridge`, `bridge_node`, `api_server`) | **Jetson** | service `ros2-llm-bridge-cpp` + `api_server` | oui sur le Jetson | port 8000 | opérationnel côté robot, **absent de la simulation** |
| Exécutif (`skill_server`) | castel-server, conteneur sim | processus | oui | action `/clawbot/execute_skill`, services de bail | opérationnel |
| Exécutif de mission (`mission_executive`) | — | non lancé en sim | **non** | action mission | absent en simulation |
| Gestionnaire de capacités | — | non lancé en sim | **non** | `/clawbot/capabilities/{list,set}`, `/clawbot/capabilities/state` | absent en sim ; **actif sur le Jetson** |
| Superviseur (`clawbot_sentinel`) | Jetson | service | oui sur le Jetson | diagnostics | actif robot ; non lancé en sim |
| Réflexes C++ (`s1_reflexes/reflex_translation_node`) | castel-server, conteneur sim | processus | oui | `/cmd_vel/*` → `/cmd_vel_safe`, `/s1/reflex/decision` | opérationnel |
| Arithmétique de sûreté (`safety_arbitrator`) | castel-server, conteneur sim | processus | oui | `/safety/{complete_pbit,arm_autonomous,disarm,…}`, `/safety/state` | opérationnel |
| SLAM (`slam_toolbox`) | castel-server, conteneur sim | processus | oui (mode `nav`) | `/scan` → `/map`, TF `map→odom` | opérationnel |
| Nav2 (controller, planner, bt, behaviors, lifecycle) | castel-server, conteneur sim | 5 processus | oui (mode `nav`) | action `/navigate_to_pose`, `/local_costmap/*`, `/global_costmap/*` | opérationnel, **abandon près du but** (§10) |
| Vision (`perception_balle`, `yolo_node`) | castel-server, conteneur sim | processus | `perception_balle` oui ; **YOLO non lancé** | `/perception/balle`, `/perception/detections` | partiel |
| MoveIt (`clawbot_moveit_config`) | — | non lancé | **non** | — | présent, **non intégré** |
| ros2_control (`gz_ros2_control`) | castel-server, dans Gazebo | plugin | oui si contrôleurs chargés | `/controller_manager/*`, `/joint_states` | opérationnel (3 articulations) |
| Gazebo (Fortress) | castel-server, conteneur sim | processus | oui | `/clock`, `/world/<monde>/*` | opérationnel |
| RViz2 | castel-server, conteneur sim | processus + fenêtre | oui (option) | `/robot_description`, `/tf`, `/map` | opérationnel |
| Pilotes réels | **Jetson** | services systemd | oui sur le robot | `ros2-driver-node`, lidar, caméras | actifs — **jamais dans la simulation** |
| Backend factice (`materiel_factice`, `capteurs_factices`) | castel-server, conteneur sim | processus | oui en mode `hil` | `/odom`, `/scan`, `/voltage` simulés | opérationnel |

`[M]` Relevé du 2026-12-31, `navigation.launch.py monde:=piece.sdf headless:=true` (16 nœuds
listés : `behavior_server`, `capteurs_factices`, `controller_server`, costmaps, `lifecycle_manager_navigation`,
`perception_balle`, `planner_server`, `reflex_translation`, `robot_state_publisher`,
`ros_gz_bridge`, `safety_arbitrator`, `scan_cadre`, `slam_toolbox`, `tf_odom`) ; les actions
`/clawbot/execute_skill` et `/navigate_to_pose` sont bien annoncées, `/skill_server` et
`/bt_navigator` n'apparaissent pas dans ce relevé (fenêtre de découverte) — à revérifier si
l'on doit s'appuyer dessus.

---

## 3. SIM, HIL et robot réel

### Ce que chaque commande lance réellement `[S]`

| Commande | Ce qu'elle fait | Gazebo ? | Pilotes matériels ? |
|---|---|---|---|
| `./clawbot sim` | `ros2 launch clawbot_sim sim.launch.py backend:=sim` (ou sil avec `--dx`) ; `backend=sim` ; S1 + réflexes + exécutif + Gazebo | **oui** | non |
| `./clawbot hil` | `commande_sil --backend hil` → `backend:=hil` : **mêmes nœuds, aucun pilote, backend factice** (`materiel_factice`, `capteurs_factices`) | **non** | non |
| `./clawbot robot` | `echo "clawbot robot : étape 2. Le déploiement sur le Jetson se fera par 'clawbot deploy'."` puis `exit 3` | non | non — **non implémenté** |

Source : `clawbot` lignes 99-231 (`commande_sim`), 218-220 (`commande_hil`), 570 (`robot`).

### Réponses directes

| Question | Réponse | Preuve |
|---|---|---|
| Gazebo utilise-t-il réellement le Jetson ? | **Non.** Gazebo tourne seul dans un conteneur sur castel-server ; aucun échange avec le Jetson. | `[M]` aucun nœud Jetson dans le graphe du domaine 30 ; Jetson sur domaine 28 |
| Quels nœuds sont exécutés sur le Jetson ? | 18 services actifs : driver base+servos, lidar, caméra poignet, EKF, SLAM, directeur S1, arbitre, sentinelle, skill-server, mission-executive, gestionnaire de capacités, health-monitor, joy-teleop, description, docs, bridge C++, rosbridge | `[M]` `systemctl list-units … | grep clawbot` |
| Le Jetson reçoit-il les capteurs de Gazebo ? | **Non.** Aucun pont de domaine n'est lancé — et il n'en existe pas dans le dépôt : le seul dossier « bridge » est `bridge_mcp/`, qui est le pont MCP, pas un pont DDS. | `[M]` 0 occurrence de `domain_bridge` dans le dépôt ; domaines 28 vs 30 |
| Les commandes du Jetson agissent-elles sur le robot virtuel ? | **Non.** Domaines différents (28 vs 30), pas de pont. | `[M]` |
| Le mode `hil` utilise-t-il encore un backend factice ? | **Oui**, c'est sa définition actuelle : `--backend hil` ⇒ `materiel_factice` + `capteurs_factices`, pas de Gazebo. | `[S]` `clawbot:218`, `sim.launch.py:138,299-310` |
| Hermes participe-t-il aux missions ? | **Non en simulation.** Il existe bien un canal `/cmd_vel/hermes` (0 éditeur, 1 abonné) et un client MCP configuré, mais rien ne les alimente. | `[M]` `ros2 topic info /cmd_vel/hermes` |
| Quel profil Hermes et quel modèle ? | Profil `default` ; modèle `deepseek-v4.1-flash:cloud` (provider `ollama-cloud`), repli `deepseek-v4.1-flash:cloud` puis `glm-5.2` | `[S]` `~/.hermes/config.yaml` |
| Les missions passent-elles par MCP, l'exécutif ou des scripts ? | **Par des scripts directs** (`scenario_mission.py`, `scenario_pince.py`) qui appellent les actions ; le chemin MCP existe mais échoue faute de gestionnaire de capacités ; l'exécutif de mission n'est pas lancé en sim. | `[M]` 4 refus MCP en 2,0 s |
| Les logiciels SIM et ROBOT sont-ils réellement communs ? | **Le code oui, la description non.** Même dépôt, même `sim.launch.py` avec `backend∈{sim,hil,robot}` ; mais Gazebo charge un SDF différent de l'URDF publié (§4). | `[S]` §4 |
| Comment RViz reçoit-il les données ? | `robot_state_publisher` publie `/robot_description` (URDF + bloc `ros2_control` injecté) et `/tf_static` ; RViz lit `/tf`, `/joint_states`, `/scan`, `/map`, `/perception/*`. | `[M]` `/robot_description` = 25 909 octets, 34 maillages, `arm_joint1..5` |

### Les six situations, distinguées

| Situation | Réalité aujourd'hui |
|---|---|
| **SIM** | Gazebo + pile complète sur castel-server, domaine 30, aucun Jetson. Démontré (déplacement, SLAM, Nav2, caméra de profondeur, bras). |
| **SIM avec Hermes** | **Non démontré.** Chaîne montée puis bloquée : MCP debout, 12 outils, mais `start_skill` refusé (capacités muettes). Seul le client de démonstration a parlé au MCP. |
| **TEST à backend factice** | `./clawbot hil` (nom trompeur) : nœuds réels, capteurs et base factices, aucun Gazebo. Démontré (déplacement 0,2305 m mesuré, refus au-delà de 2 m). |
| **HIL avec véritable Jetson** | **Absent.** Jetson joignable (ping 163 ms moyen, SSH OK) mais sa pile tourne en domaine 28 avec ses pilotes actifs ; aucun mode ne le fait rejoindre Gazebo. |
| **HIL avec Hermes** | **Absent.** Le client MCP d'Hermes pointe le Jetson `:8090`, service **inactif et désactivé**, connexion refusée. |
| **ROBOT** | `./clawbot robot` n'existe pas (sortie 3). Le robot tourne via ses services systemd, hors de ce harnais. |

### Travaux minimaux pour un véritable HIL cognitif

1. **Un seul point d'entrée de description** : que Gazebo et RViz chargent la même géométrie (§4) — sinon « HIL » compare deux robots différents.
2. **Mode `hil-jetson`** : un lancement qui, sur le Jetson, arrête les pilotes réels (`ros2-driver-node`, lidar, caméras, arm-controller), force `ROS_DOMAIN_ID=30`, démarre **uniquement** nœuds cognitifs (director S1, arbitre, skill-server, capacité, mission, EKF sur capteurs simulés) et **n'ouvre aucun périphérique**.
3. **Inhibition prouvée** : vérifier que les moteurs et servos sont hors d'action pendant l'essai (coupure d'alimentation d'étage ou relais), pas seulement « le driver est arrêté ».
4. **Pont explicite ou domaine unique** : ni `domain_bridge` implicite, ni deux domaines à la fois.
5. **Horloge** : `use_sim_time=true` partout côté Jetson, sinon dérives TF.
6. **Chaîne Hermes → MCP → exécutif** : activer `clawbot-mcp-http`, lancer le gestionnaire de capacités en sim, et router MCP vers le domaine de la simulation.

Aucune de ces six actions n'est faite. Elles ne demandent aucune pièce mécanique.

---

## 4. Comparaison des modèles Gazebo et RViz

### Descriptions réellement chargées

| Élément | Chemin / valeur | Preuve |
|---|---|---|
| URDF chargé | `urdf/clawbot_x3plus.urdf` (35 références `mesh`, 25 articulations) | `[S]` `sim.launch.py:84-86` ; `[M]` `/robot_description` |
| XACRO | **non utilisé** ; le lancement lit un `.urdf` plat | `[S]` |
| SDF Gazebo | `clawbot_sim/models/clawbot/model.sdf` (25 géométries primitives, **aucun maillage**) | `[S]` ; `[M]` `grep -c mesh` = 0 |
| Maillages | `yahboomcar_description/yahboomcar_description/meshes/**/*.STL` (72 fichiers STL/DAE dans le dépôt) | `[S]` |
| Modèle Yahboom d'origine | `yahboomcar_description/urdf/yahboomcar_X3.urdf.xacro`, `yahboomcar_X3_robot2.urdf` | `[S]` |
| Script de génération | **aucun** : le SDF est écrit à la main ; le lancement n'injecte que le bloc `ros2_control` dans la chaîne `/robot_description` | `[S]` `sim.launch.py:70-125` |
| Configuration ros2_control | `clawbot_sim/config/controleurs.yaml` (`bras_controller` sur `arm_joint1..3`, `pince_controller` sur `grip_joint`) | `[S]` |
| MoveIt | `clawbot_moveit_config/config/clawbot_x3plus.srdf`, `launch/move_group.launch.py` — **non lancé en simulation** | `[S]` |
| `robot_description` publié | 25 909 octets, 34 `mesh`, `arm_joint1..5`, `grip_joint`, bloc `ros2_control` + plugin `gz_ros2_control`, **0** occurrence de `bras_colonne`/`pince_mobile` | `[M]` |

### Comparaison point par point

**[corrigé 2027-01-01]** Ce tableau décrit l'état au 2026-12-31. Depuis les commits `fdeeee6`
et `8d50b83`, Gazebo ne charge plus `clawbot_sim/models/clawbot/model.sdf` : `sim.launch.py`
appelle `clawbot_sim/scripts/generer_modele.py`, qui produit l'URDF **et** le SDF depuis
`urdf/clawbot.urdf.xacro` par conversion officielle `ign sdf -p`. Le bras simulé a donc
**cinq axes et une pince articulée**, comme l'URDF, et `<mimic>` est recopié à l'exécution par
`clawbot_sim.mimic_pince`. Les lignes ci-dessous sont conservées pour mémoire : elles ne
décrivent plus le dépôt.

| Élément | URDF (RViz, MoveIt) | SDF (Gazebo) | Écart |
|---|---|---|---|
| Châssis | maillage `base_link.STL` | 1 boîte + 1 cylindre, masse 1,2 kg | **visuel** + inertiel |
| Dimensions | issues du maillage | boîte déclarée dans le SDF | à confronter pièce en main `[I]` |
| Roues mecanum | 4 maillages, joints `continuous` axe `0 0 1`, rpy ±1,5703 | 4 cylindres r=0,040 L=0,043, joints `revolute` axe `0 1 0`, positions identiques (±0,1125 / ±0,105 / −0,036) | **axe de rotation différent** ; galets mecanum absents dans les deux |
| LiDAR | `laser_link` en (0,10478 ; 0 ; 0,03190) | identique (0,10478 ; 0 ; 0,0319) | **aucun** |
| Caméra Astra | `camera_link` en (−0,043645 ; 0 ; 0,41955) | identique (−0,0436 ; 0 ; 0,4196) | **aucun** |
| Caméra de poignet | `mono_link` + `wrist_camera_optical_frame` (intrinsèques « à confirmer » dans le fichier) | **absente** ; `/wrist_camera/image_raw` a 0 éditeur | **manquante en simulation** |
| Bras | 5 articulations `revolute` (`arm_joint1..5`) + `grip_joint` revolutive + 5 doigts `continuous` | 3 articulations (`arm_joint1` yaw z, `arm_joint2` y, `arm_joint3` y) + `grip_joint` **prismatique** | **cinématiques incompatibles** |
| Géométrie bras | segments 0,0405 / 0,0829 / 0,0829 ; épaule (0,09825 ; 0 ; 0,102) | colonne 0,075 → 0,105 → 0,225 ; bras 0,30 m horizontal ; mors +0,055 m | **mécanismes différents** |
| Pince | mors articulés (doigts `rlink*`/`llink*`), `grip_joint` −1,54…0 rad | mors **prismatique** 0…0,026 m | **type d'articulation différent** |
| Articulations | 25 `joint` | 13 `joint` | — |
| Repères TF | `base_footprint→base_link→{laser,imu,camera,arm_link1..5,mono_link,fingers}` | `base_footprint→base_link→{laser,imu,camera,bras_colonne→bras_haut→bras_avant→poignet→pince_mobile}` | **arbres incompatibles sous `arm_link1`** |
| Positions initiales | URDF à 0 ; robot réel : `[0, 1,5708, −1,5708, −1,5708, 0]` | à 0 | — |
| Visuel | 34 maillages STL | 25 primitives | **c'est la cause de l'écart d'apparence** |
| Collision | maillages (URDF), non utilisés par Gazebo ici | primitives (boîtes/cylindres/sphères) | collisions **différentes** |

### Pourquoi l'apparence diffère

Deux descriptions maintenues séparément : l'URDF est un modèle **maillé** (34 STL, apparence
du Yahboom réel), le SDF est un modèle **primitif** écrit pour la simulation. Gazebo ne lit
jamais l'URDF : `poser_robot.sh` insère `models/clawbot/model.sdf`. RViz ne lit jamais le SDF :
il affiche `/robot_description`, c'est-à-dire l'URDF. Ils ne peuvent donc pas se ressembler.

### Les écarts sont-ils seulement visuels ? **Non.**

- **Cinématique** : le bras simulé a 3 degrés de liberté et une pince prismatique ; le bras
  décrit par l'URDF/MoveIt en a 5 avec une pince articulée. Une trajectoire MoveIt calculée
  sur l'URDF n'est pas exécutable sur le SDF (articulations `arm_joint4/5` inexistantes).
- **Collisions** : les primitives du SDF ne reproduisent ni la forme du châssis ni les mors ;
  les contacts en saisie sont donc ceux d'un modèle approché.
- **Perception** : la caméra de poignet existe en TF mais pas en simulation — toute
  perception « par la pince » est nulle dans Gazebo.
- **Dynamique** : masses et inerties sont des valeurs de primitives (base 1,2 kg, roues 50 g),
  non issues du modèle réel.

### Peut-on partager une description unique ?

Oui, techniquement : Gazebo Fortress accepte un URDF (via `gz_ros2_control`, déjà utilisé) et
lit les balises `<gazebo>` pour les capteurs et les plugins ; la voie usuelle est un XACRO
unique produisant l'URDF (RViz/MoveIt) et un SDF dérivé au lancement (`gz sdf -p`).
Le dépôt en est déjà à mi-chemin (injection `ros2_control` dans `robot_description`).
**Non fait** — c'est une décision d'architecture à valider (§10).

---

## 5. Captures comparatives

**Deux captures livrées, quatre non obtenues.** Première tentative ratée pour une raison
identifiée depuis : la cible de capture était la **fenêtre de composition Mutter**
(`0x6000da "Gazebo": ("mutter-x11-frames" …)`), qui rend une image noire et figée. Les
fenêtres **client** capturées directement donnent, elles, une image réelle.

| Essai | Cible | Résultat |
|---|---|---|
| Racine, bras à 0,0,0 | `xwd -root` | md5 `0bca86ba…`, luminance 16/255 |
| Racine, bras à 0,5 ; −0,8 ; 1,1 | `xwd -root` | **même md5** |
| Racine | `ffmpeg -f x11grab -i :1` | **même md5**, luminance 16/255 |
| Cadre Mutter « Gazebo » | `xwd -id 0x6000da` | md5 identiques avant/après mouvement |
| **Client `ign-gazebo-gui`** | `xwd -id 0x2800010` | **image réelle, YAVG 118** |
| **Client `rviz2`** | `xwd -id 0x3400014` | **image réelle, YAVG 124** |

### Livrées (`docs/captures/`)

| Fichier | Contenu | Configuration articulaire | Provenance |
|---|---|---|---|
| `gazebo_pose_nulle.png` | Gazebo, robot complet, vue du monde `pince.sdf` | toutes articulations à **0** (contrôleurs non chargés) | `xwd -id 0x2800010`, YAVG 118,2 |
| `rviz_pose_nulle.png` | RViz, même configuration, vue par défaut `clawbot.rviz` | idem | `xwd -id 0x3400014`, YAVG 124,2 |

Même configuration articulaire dans les deux outils : les deux images sont donc comparables
au sens demandé. Elles ne partagent pas le même point de vue — Gazebo suit la caméra déclarée
dans `<gui>` du monde, RViz son contrôleur de vue ; forcer un point de vue identique
demanderait de piloter les deux caméras, ce qui n'est pas fait.

### Non obtenues, avec la raison

- **Bras déployé (couple 3-4)** : la tentative a échoué parce que les `spawner` de contrôleurs
  n'ont pas abouti (attente de `controller_manager` bloquée, 400 s, puis
  `Failed to check if action server is available: rcl node's context is invalid`). Le bras
  est donc resté à zéro dans les deux captures livrées.
- **Affichage des collisions dans Gazebo** : nécessite une action de menu dans l'interface ;
  `xdotool` et `wmctrl` sont **absents** de l'hôte, donc non automatisable ici. La géométrie de
  collision est en revanche documentée par le SDF (§4, §7).
- **Robot physique / photographies** : aucune photographie dans le dépôt `[I]`. Je ne fabrique
  pas de mesure physique manquante.

Pose prévue pour la reprise (celle des mesures) : `arm_joint1 = 0,30`, `arm_joint2 = −0,55`,
`arm_joint3 = 0,85` rad, `grip_joint = 0,03` m.

**Photographies du robot** : aucune dans le dépôt `[I]`. Je ne fabrique pas de mesure
physique manquante ; les proportions réelles ne sont donc pas confrontées ici.

---

## 6. Modélisation du bras

### URDF (ce que voit RViz et MoveIt) + servo réel

| Articulation ROS 2 | Servo physique | Type URDF | Axe | Origine (parent) | Limites | Position initiale | Convention de signe |
|---|---|---|---|---|---|---|---|
| `arm_joint1` | 1 | revolute | `0 0 −1` | (0,09825 ; 0 ; 0,102) depuis `base_link` | ±1,5708 rad | 0,0 | `deg = 90 + 57,2958·q` |
| `arm_joint2` | 2 | revolute | `0 0 −1` (rpy −1,5708) | (0 ; 0 ; 0,0405) depuis `arm_link1` | ±1,5708 rad | 1,5708 | idem |
| `arm_joint3` | 3 | revolute | `0 0 −1` | (0 ; −0,0829 ; 0) | ±1,5708 rad | −1,5708 | idem |
| `arm_joint4` | 4 | revolute | `0 0 −1` | (0 ; −0,0829 ; 0) | ±1,5708 rad | −1,5708 | idem — **retour d'angle invalide (−5° constant)** |
| `arm_joint5` | 5 | revolute | `0 0 1` (rpy 1,5708) | (−0,00215 ; −0,17455 ; 0) | −1,5708…3,14159 rad | 0,0 | idem |
| `grip_joint` | 6 | revolute | `0 0 1` (rpy 0 −1,5708 0) | (−0,0035 ; −0,012625 ; −0,0685) | −1,54…0 rad | −0,265222 | `deg = 180 + 116,883·q` |
| `rlink_joint2/3`, `llink_joint1/2/3` | — | continuous | `0 0 1` | mors | — | 0 | — |
| `mono_joint` | — | fixed | — | sur `arm_link4` | — | — | — |

`[S]` `urdf/clawbot_x3plus.urdf`, `clawbot_arm_controller/config/arm_controller.yaml`.
Les zéros servo (90° partout, 180° pour la pince) sont **la convention documentée, pas une
calibration** : le fichier le dit explicitement (« le zéro mécanique de chaque servo n'est
pas identifié sur ce robot »). `[S]`

### SDF (ce que simule Gazebo)

| Articulation SDF | Type | Axe | Origine (enfant) | Limites | Remarque |
|---|---|---|---|---|---|
| `arm_joint1` | revolute | `0 0 1` (yaw) | `bras_haut` (−0,05 ; 0 ; 0,105) | **aucune déclarée** | tourne la colonne |
| `arm_joint2` | revolute | `0 1 0` | `bras_avant` (−0,05 ; 0 ; 0,225) | aucune | élévation |
| `arm_joint3` | revolute | `0 1 0` | `poignet` (0,25 ; 0 ; 0,225) | aucune | avant-bras 0,30 m |
| `grip_joint` | **prismatic** | `0 1 0` | `pince_mobile` (0,305 ; −0,05 ; 0,225) | aucune | ouverture 0…0,026 m |
| `colonne_joint` | fixed | — | `bras_colonne` (−0,05 ; 0 ; 0,075) | — | socle |

`[S]` `clawbot_sim/models/clawbot/model.sdf`.

### Conséquences

- **Segments** : URDF 0,0405/0,0829/0,0829 m ; SDF 0,12 vertical + 0,30 horizontal. Les deux
  modèles ne décrivent pas le même bras.
- **Épaule** : URDF (0,098 ; 0 ; 0,102) ; SDF yaw à (−0,05 ; 0 ; 0,105), élévation à
  (−0,05 ; 0 ; 0,225). L'épaule simulée est **5 cm en retrait et 12 cm plus haut**.
- **Mors** : URDF articulés ; SDF prismatiques, ouverture linéaire.
- **Point de préhension** : le script `scenario_pince.py` utilise `EPAULE_X=−0,05`,
  `EPAULE_Z=0,225`, `PORTEE_1=0,30`, `PORTEE_2=hypot(0,055 ; 0,012)` — ce sont **les valeurs du
  SDF**, pas celles de l'URDF. `approche.py` (ajouté aujourd'hui) reprend ces valeurs.
- **Portée** : 0,356 m depuis l'axe d'épaule simulé ⇒ 0,255 m du centre de la base à 4 cm de
  hauteur. Saisie au sol : impossible (voir §10).
- **Saisie sur table** : possible en géométrie (fenêtre 0,22–0,305 m pour un objet à 20 cm),
  non démontrée.
- **FK/IK** : `scenario_pince.ik_2r`/`fk_2r` implémentent le bras **SDF** (2R planaire + yaw).
  Aucune IK n'existe pour le bras URDF à 5 axes ; MoveIt n'est pas lancé.
- **MoveIt** : utilise l'URDF (SRDF `clawbot_x3plus.srdf`) — donc **une troisième cinématique**,
  différente de celle que Gazebo exécute.
- **Articulations dans RViz** : ce sont les **positions simulées** publiées par
  `gz_ros2_control` sur `/joint_states`, pour les 3 articulations que le SDF possède ; les
  articulations `arm_joint4/5` restent à 0. Sur le robot, la position publiée n'est **pas
  mesurée** : le MCU ne renvoie pas la position du bras, `initial_positions` est une hypothèse.
- **Caméra de pince** : présente en TF (`wrist_camera_optical_frame`), **absente** de Gazebo.

### Causes connues des échecs de préhension

1. **Mors prismatiques dans un corps rigide** : la fermeture pince le cube sans compliance ;
   le contact dépend entièrement de la friction déclarée (balle : `mu=mu2=0,6`).
2. **Aucun contrôle d'effort** : `command_interfaces: [position]` uniquement ; pas de couple,
   pas de détection de contact.
3. **Précision d'arrivée** : erreur de suivi de quelques millimètres, corrigée en renvoyant
   deux fois la consigne (`scenario_pince.py`).
4. **Géométrie incompatible avec les protections** : le bras atteint 0,255 m du centre à 4 cm
   de hauteur, Nav2 interdit 0,26 m et le réflexe arrête à 0,51 m (§10).

### Dernier taux et définition exacte d'une saisie réussie

- Dernière mesure : **6/10** (critère 8/10), verdict `INSUFFISANT`.
- Définition retenue `[S]` `scenario_pince.py:283-289` : le cube est déplacé et sa **hauteur
  réelle dans Gazebo** augmente d'au moins `SEUIL_SAISIE_M = 0,03 m` après que le bras a monté
  de 8 cm. Ce n'est donc pas « la pince s'est fermée », ni « le skill a répondu SUCCEEDED » :
  c'est l'objet qui doit être **soulevé**.
- Les 10 essais varient la position du cube de ±8 mm en x et y (séquence fixe).

---

## 7. Fidélité physique de Gazebo

### Base

| Aspect | Réalité simulée | Preuve |
|---|---|---|
| Backend | **cinématique** : `ignition::gazebo::systems::VelocityControl` sur `base_link` | `[S]` `model.sdf:442` |
| Backend dynamique | `MecanumDrive` décrit mais **commenté** ; mesuré : 0,000 m en latéral avec des roues sans galets | `[S]` `model.sdf:377-404` |
| Inertie / masse | base 1,2 kg, inerties de boîte (0,00337) ; roues 50 g (`2,77e-5`) | `[S]` |
| Contact des roues | **non simulé** (vitesse imposée au corps) | `[S]` |
| Friction / patinage | **non simulés** | `[S]` |
| Accélération / freinage | imposés par la consigne, sans dynamique | `[S]` |
| Odométrie | `OdometryPublisher` à 20 Hz : **vérité terrain**, pas un comptage d'encodeurs — ne dérive pas, contrairement au robot | `[S]` `model.sdf:454-462` |

### Bras et pince

| Aspect | Réalité simulée |
|---|---|
| Masses / inerties | primitives (cylindres/boîtes), valeurs déclarées, non issues du modèle réel |
| Contrôleurs | `joint_trajectory_controller` en **position** sur `arm_joint1..3` et `grip_joint` |
| Couple / effort | **aucune interface d'effort** |
| Contact | collisions primitives ; mors prismatiques |
| Friction | surfaces déclarées au niveau du SDF, non mesurées |
| Compliance | **absente** ; pas de contrôle d'impédance |

### Capteurs : configuré vs mesuré vs matériel

| Capteur | Configuré `[S]` | Mesuré `[M]` | Matériel connu | Verdict |
|---|---|---|---|---|
| LiDAR | `gpu_lidar`, 10 Hz, 360 échantillons, 360°, 0,05–8 m, **sans bruit** | **8,27 Hz** | YDLIDAR TG30 (Jetson) | fréquence tenue à 83 %, pas de bruit → **simplifié** |
| IMU | 50 Hz, bruit gaussien 0,002 rad/s (gyro) et 0,02 m/s² (accel) | **43,8 Hz** | IMU du MCU `[I]` | réaliste en bruit, cadence 88 % |
| RGB Astra | 30 Hz, 640×480, FOV 1,047 rad (60°) | **6,68 Hz** | Astra (60° annoncés) | **fréquence divisée par 4,5** → ne pas conclure sur la charge vidéo |
| Profondeur Astra | 30 Hz, 640×480 | **10,38 Hz** | Astra | idem |
| Caméra de poignet | — | **0 éditeur** | USB 0c45:6340 sur le robot | **absente** |
| Odométrie | 20 Hz (vérité terrain) | **14,79 Hz** | encodeurs + EKF | nature différente (pas de dérive) |
| Articulations | `gz_ros2_control` | **428 Hz** | 20 Hz sur le robot (MCU) | **20× trop rapide**, sans bruit |

### Ressources et temps réel (monde `piece.sdf`, `headless:=true`)

| Mesure | Valeur |
|---|---|
| Real Time Factor | **0,9915** (trois échantillons : 0,9915 / 0,9915 / 0,9914) |
| CPU conteneur | **1102 %** (≈ 11 cœurs) |
| RAM conteneur | **871,5 Mio** / 125,6 Gio |
| GPU | **0 %**, 205 Mio / 16 380 Mio sur RTX 4060 Ti |

Lecture : la simulation tient le temps réel **sans GPU** — le rendu des capteurs est logiciel
(`LIBGL_ALWAYS_SOFTWARE=1`), ce qui explique les caméras à 6,7/10,4 Hz et le LiDAR à 8,3 Hz.
Avec un rendu GPU, ces cadences devraient revenir vers les valeurs configurées ; **non mesuré**.

### Ce qui est réaliste, simplifié, fictif

- **Réaliste** : géométrie du châssis, positions du LiDAR et de l'Astra, cinématique de la base
  holonome (une fois le backend cinématique assumé), absence de dérive d'odométrie assumée.
- **Simplifié** : inerties primitives, pas de dynamique de roues, pas de bruit LiDAR/caméra,
  fréquences réelles inférieures aux configurations.
- **Fictif** : **[corrigé 2027-01-01]** le bras à 3 axes et la pince prismatique ont disparu du modèle généré (cinq axes + pince articulée depuis `fdeeee6`) ; reste la caméra de poignet, absente de la simulation,
  c'est-à-dire précisément ce qui fait un jumeau numérique de manipulation.

---

## 8. État fonctionnel

| Fonctionnalité | Implémentée | Démontrée SIM | Démontrée avec Hermes | Démontrée Jetson | Démontrée robot physique | Défauts connus | Preuve |
|---|---|---|---|---|---|---|---|
| Déplacement manuel | oui | partiel | non | oui (joy-teleop actif) | oui (2026-11-11, servos) | jeton/armement requis | `[S]` services ; `[M]` |
| Déplacement autonome | oui | **oui** | non | non | non | déficit additif ≈ 0,02 m | `[M]` 0,281 m pour 0,30 |
| Réflexes / obstacles | oui (C++) | oui | non | oui (service actif) | oui | arrête la base à 0,51 m d'un objet bas | `[M]` `status: obstacle` |
| SLAM | oui | **oui** | non | oui (service actif) | oui | carte 14 176 octets, retour 0,0924 m | rapport 30/12 |
| Nav2 | oui | **partiel** | non | non | non | abandon près du but (§10) | `[M]` `Failed to make progress` |
| Exploration autonome | **[corrigé 2027-01-01]** oui (`launch/exploration.launch.py`, `explore_lite`, commit `d6334ac`) | non | non | non | non | jamais joué avec S1 dans la boucle : la rotation par goal échoue (voir `docs/PLAN.md` P3-01) | `[S]` |
| Cartographie 3D | **[corrigé 2027-01-01]** oui, `slam3d/launch/scan3d.launch.py` (RTAB-Map, recalage LiDAR, aucune TF publiée). `slam3d.launch.py` est l'ancien lancement, à ne plus utiliser : `icp_odometry` y publie `odom → base` en concurrence avec l'EKF | **oui** (commit `488e365`) | non | non | non | `rtabmap_ros` **présent** dans l'image `clawbot/lab-desktop:humble-carto` (0.23.13) ; absent de `humble-urdf` | `[S]`, `[J]` |
| Détection YOLO | oui (`yolo_node`) | **non lancée** | non | non | non | poids/modèle non fournis dans la sim | `[S]` |
| Localisation d'objets | oui (`perception_balle`) | **oui** | non | non | non | écart 0,038 m mesuré | rapport 30/12 |
| MoveIt | oui (`clawbot_moveit_config`, `launch/move_group_sim.launch.py` avec `execution:=true`) | **[corrigé 2027-01-01]** partiel : mesure B.10 lancée le 2027-01-01, non terminée | non | non | non | exécution jamais prouvée ; géométrie désormais issue du même XACRO que Gazebo | `[S]` |
| Mouvement du bras | oui | **oui** | non | oui (`arm_controller`) | oui (2026-11-11) | **[corrigé 2027-01-01]** `arm_joint4` bouge ; zéros non calibrés | `[S]`/`[P]` `b9-pince.json` |
| Préhension | oui | **[corrigé 2027-01-01]** six articulations vérifiées à trois poses, 9 vérifications sur 9, écart 0,0 rad ; la saisie complète n'est pas remesurée | non | non | non | mors prismatiques en simulation, pas d'effort mesurable | `[P]` `docs/preuves/2027-01-01-carto/b9-pince.json` |
| Transport d'objets | partiel | **non** | non | non | non | jamais démontré | — |
| Mission complète | oui | **non** | non | non | non | approche abandonnée | `[M]` |
| Hermes + MCP | oui | **non** | non | non (service MCP inactif) | non | capacités muettes en sim ; :8090 refusé | `[M]` |
| Honcho | oui (mémoire) | — | non | non | non | non réintégré aux missions | — |
| RAG | oui (outillage) | — | non | non | non | non branché sur le robot | — |
| Dreaming | oui (outillage) | — | non | non | non | non démontré | — |
| Auto-amélioration | partielle (skills) | — | non | non | non | non démontrée | — |
| RViz | oui | **oui** | non | — | — | affiche l'URDF, pas le SDF | `[M]` |
| HIL (vrai Jetson) | **non** | non | non | non | non | mode `hil` = backend factice | `[S]` |
| Robot physique | services actifs | — | non | oui | **partiel** (bras 2026-11-11) | servo 3 renvoie −1 | `[S]` V3 §135 |

Aucun pourcentage : la colonne « démontrée » dit ce qui a été vu, pas ce qui est écrit.

---

## 9. État du robot physique

Informations disponibles aujourd'hui, sans mouvement déclenché.

| Élément | État | Source |
|---|---|---|
| Jetson | joignable : `yahboom`, `5.15.148-tegra`, ping OK (163 ms moyen — Wi-Fi, la V3 demande l'Ethernet) | `[M]` |
| Système | L4T R36.4.7 (JetPack 6), ROS 2 Humble, 15 Go de RAM dont 3 utilisés, charge 2,49 | `[M]` |
| Version déployée | `~/clawbot` HEAD `4bed855` (2026-12-28 18:04) ; ce commit **n'existe pas** dans le clone local ⇒ écart exact avec `main` **inconnu** ``[I]`` | `[M]` |
| Services actifs | 18 services `clawbot*` + `ros2-driver-node`, `ros2-hardware-service`, `rosbridge` | `[M]` |
| Domaine ROS | **28** dans tous les units (production) | `[M]` |
| Servo 3 | **renvoie −1** ; `arm_rest` échoue ; le −1 tombe dans la tolérance ±5° d'un bras replié (piège documenté) | `[S]` V3 §135 |
| Bras | `clawbot-arm-controller` **non actif** dans la liste des services en cours ; zéros servo non calibrés ; servo 4 à retour invalide (−5° constant) | `[M]`, `[S]` |
| Moteurs base | driver actif (`ros2-driver-node`) | `[M]` |
| LiDAR | service actif (`clawbot-lidar`) | `[M]` |
| Caméra Astra | service actif (`ros2-hardware-service`) — présence confirmée par service, image non vérifiée ``[I]`` | `[M]` |
| Caméra de poignet | service actif (`clawbot-wrist-camera`) | `[M]` |
| IMU / STM32 | non interrogés aujourd'hui (pas de mesure passive disponible sans solliciter le driver) ``[I]`` | — |
| MCP robot | `clawbot-mcp-http.service` : **inactive + disabled**, dernier `Result=success` ; port 8090 refusé | `[M]` |
| Ancien bridge LLM | `api_server` en écoute sur `:8000` | `[M]` |

### Ce qui exige les mains de l'opérateur

1. **Servo 3** : diagnostic mécanique/électrique, remplacement, puis recalage du zéro.
2. **Calibration des zéros** de tous les servos (`scripts/set_arm_zeros.py`, procédure
   `etalonnage_bras`) — impossible à faire sans voir le bras bouger.
3. **Intrinsèques de la caméra de poignet** (le fichier dit « à confirmer »).
4. **Masse et dimensions réelles** du châssis, du bras et des mors (pour rendre le modèle
   inertiel crédible).
5. **Vérification de l'inhibition** (alimentation d'étage) avant tout essai HIL.

---

## 10. Préparer la suite

| # | Problème | Cause | Fichiers | Dépendances | Correctif minimal | Démonstration attendue | Opérateur ? |
|---|---|---|---|---|---|---|---|
| 1 | **[fait en simulation le 2027-01-01]** Jumeau numérique infidèle | Deux descriptions maintenues : URDF maillé (RViz/MoveIt) ≠ SDF primitif 3 axes (Gazebo). **Corrigé** : `generer_modele.py` produit les deux depuis `urdf/clawbot.urdf.xacro` ; il reste deux fichiers URDF en parallèle (`clawbot.urdf.xacro` et `clawbot_x3plus.urdf`), voir `docs/PLAN.md`, défauts ouverts | `urdf/clawbot_x3plus.urdf`, `clawbot_sim/models/clawbot/model.sdf`, `clawbot_sim/launch/sim.launch.py` | géométrie réelle, masses | Décider la source unique (XACRO → URDF + SDF dérivé) ; à défaut, **aligner le SDF sur l'URDF** pour le bras et la pince, et documenter l'écart | Même pose articulaire, même silhouette dans Gazebo et RViz ; captures comparatives | oui pour les dimensions et masses |
| 2 | Jetson absent de Gazebo | Mode `hil` = backend factice ; aucun mode « Jetson rejoint Gazebo » ; domaines 28/30 sans pont | `clawbot`, `clawbot_sim/launch/sim.launch.py`, `systemd/*` | arrêt des pilotes réels, inhibition moteurs | Ajouter `hil-jetson` : arrêt des pilotes, `ROS_DOMAIN_ID=30`, nœuds cognitifs seuls, `use_sim_time` | Le Jetson publie `/scan`/`/odom` consommés par Nav2 lancé sur la station ; aucun périphérique ouvert | **oui** (inhibition + câble Ethernet) |
| 3 | Hermes ne pilote pas Gazebo | Gestionnaire de capacités et exécutif de mission absents du lancement sim ; manifeste par défaut `/home/jetson/...` ; `mcp` absent de l'image de simulation ; MCP robot désactivé | `clawbot_sim/launch/sim.launch.py`, `clawbot_capabilities/config/capabilities.yaml`, `clawbot_capabilities/clawbot_capabilities/gestionnaire.py`, `~/.hermes/config.yaml` | n°1 et n°2 | Manifeste de profil SIM (unités non systemd) + lancer les deux nœuds + `mcp` dans l'image sim + MCP sur le domaine de la sim | Mission demandée en langage naturel depuis Hermes, exécutée, effets mesurés | non (sauf validation du manifeste) |
| 4 | Navigation/exploration incomplètes | Contrôleur de progression corrigé, mais arrêt constant à ~0,5 m d'un objet : écho fixe à 0,308 m dans le cône frontal (ni la cible, ni la carte) | `clawbot_sim/config/nav2.yaml`, `s1_reflexes/src/*`, `clawbot_sim/config/pont.yaml` | n°1 | Identifier l'écho (poses réelles des liens du bras vs plan de balayage à 3,2 cm) ; si c'est le bras, changer la **pose de repos**, pas le seuil ; puis `explore_lite` | Goal `SUCCEEDED` à 0,26 m de la cible ; exploration complète avec retour et carte enregistrée | non |
| 5 | **[corrigé 2027-01-01]** Cartographie 3D | Le lancement existe (`slam3d/launch/scan3d.launch.py`, commit `488e365`) et `rtabmap_ros` 0.23.13 est **présent** dans l'image `clawbot/lab-desktop:humble-carto` ; `slam3d.launch.py` est l'ancien lancement, à ne plus utiliser. Restent : bruit capteur réaliste, exploration avec S1 | `slam3d/launch/slam3d.launch.py`, `clawbot_sim/models/clawbot/model.sdf` | n°1 | Installer `rtabmap_ros` dans l'image, réutiliser RGB-D + TF existants, ajouter bruit aux capteurs | Nuage PLY d'une pièce, trois distances vérifiées dans la reconstruction | non |
| 6 | Saisie/transport non démontrés | **[corrigé 2027-01-01]** le bras simulé a désormais cinq axes et une pince articulée issue du même XACRO ; six articulations vérifiées, écart 0,0 rad (`b9-pince.json`) ; pas d'effort ; objet au sol hors de portée (0,255 m contre 0,26 m et 0,51 m) | `clawbot_sim/models/clawbot/model.sdf`, `clawbot_sim/scripts/scenario_pince.py`, `clawbot_sim/clawbot_sim/approche.py` | n°1 | Aligner le bras sur l'URDF (5 axes + mors articulés) ; ajouter une interface d'effort ; viser un objet sur support | ≥ 8/10 saisies avec positions variées, transport et dépôt mesurés | oui (dimensions des mors, efforts) |
| 7 | Transfert vers le robot | Servo 3 en panne ; zéros non calibrés ; servo 4 muet ; écart de version Jetson inconnu | `clawbot_arm_controller/config/arm_controller.yaml`, `scripts/set_arm_zeros.py`, systemd | n°6 | Réparer servo 3, calibrer les zéros, resynchroniser le dépôt du Jetson | Le même scénario, exécuté sur le robot, avec les mêmes seuils | **oui** |

### Ordre de développement proposé (court, réutilisation d'abord)

1. **Description unique** (problème 1) — sans elle, tout le reste mesure un modèle faux. Commencer
   par le bras et la pince, pas par les maillages du châssis.
2. **Écho du cône frontal** (problème 4, volet arrêt) — mesure immédiate, coût faible, débloque
   l'approche et donc les problèmes 3 et 6.
3. **Capacités + MCP en simulation** (problème 3) — réutilise l'existant ; donne à Hermes un
   chemin réel vers Gazebo.
4. **HIL Jetson** (problème 2) — une fois 1 et 3 faits, sinon on compare deux robots.
5. **Saisie/transport** (problème 6) — dépend de 1 et de 2.
- **Cartographie 3D** (problème 5) et **exploration** (fin du 4 : `explore_lite` est **absent
du dépôt**, 0 occurrence) — indépendants, à mener dès que l'image est reconstruite.
7. **Robot physique** (problème 7) — en parallèle des 5 et 6, gated par le servo 3.

### Ce qui reste explicitement inconnu

- L'écart exact entre `main` (`5c1e9b8`) et le Jetson (`4bed855`) : le commit du Jetson n'est pas
  dans le clone local, et je n'ai pas fetche.
- L'état de l'IMU et du STM32 du robot aujourd'hui (non interrogés).
- Les dimensions et masses réelles du châssis, du bras et des mors.
- La nature exacte de l'objet à 0,308 m dans le cône frontal (hypothèse : un lien du bras dans le
  plan de balayage ; **non prouvé**).
- Les intrinsèques de la caméra de poignet.
- Le rendu des captures comparatives (framebuffer inexploitable, §5).

---

## Références GitHub

Dépôt : `git@github.com:morgoth31/clawbot.git`, branche `main`, commit `5c1e9b8`.

| Fichier | Rôle dans ce dossier |
|---|---|
| `CLAWBOT_SPEC_V3.md`, `AGENTS.md` | références de travail |
| `clawbot` | harnais : `sim`, `sil`, `hil`, `demo`, `mission`, `pince`, `nav`, `robot` |
| `clawbot_sim/launch/sim.launch.py` | composition de la pile, injection `ros2_control`, modes |
| `clawbot_sim/launch/navigation.launch.py` | SLAM + Nav2 |
| `clawbot_sim/models/clawbot/model.sdf` | **[corrigé 2027-01-01]** ancien modèle Gazebo (primitives, bras 3 axes), **plus chargé** : le SDF est généré depuis `urdf/clawbot.urdf.xacro` par `generer_modele.py` |
| `urdf/clawbot_x3plus.urdf` | **modèle RViz/MoveIt** (maillages, bras 5 axes) |
| `clawbot_sim/config/{controleurs,nav2, pont, slam}.yaml` | contrôleurs, Nav2, pont GZ↔ROS, SLAM |
| `clawbot_sim/clawbot_sim/approche.py`, `clawbot_sim/test/test_approche.py` | géométrie d'approche (9 tests) |
| `clawbot_sim/scripts/{scenario_mission,scenario_pince,diagnostic_approche,demo_taches}.py` | scénarios et mesures |
| `clawbot_arm_controller/config/arm_controller.yaml` | mapping servo ↔ articulation |
| `clawbot_moveit_config/config/clawbot_x3plus.srdf` | MoveIt (non lancé) |
| `clawbot_sim/worlds/{piece,mission,pince,profondeur,balle_surelevee}.sdf` | mondes |
| `docs/captures/README.md` | pourquoi les captures manquent, et comment les refaire |

Ni l'URDF ni le SDF ne sont générés localement : les deux sont dans le dépôt, aux chemins
ci-dessus. Aucun fichier n'est absent du dépôt pour cette analyse.
