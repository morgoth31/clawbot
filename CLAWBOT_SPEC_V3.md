# Clawbot : spécification V3

30 décembre 2026. Ce document remplace la spécification V2.1, le plan V1.1, les politiques et les guides V2.
Il se lit avec un seul autre fichier : `AGENTS.md`, le protocole de travail d'Hermes.
Les anciens documents restent consultables dans l'archive, mais plus personne ne travaille dessus.

## 1. Le but

Clawbot (ROSMASTER X3 Plus, Jetson Orin NX, ROS 2 Humble) doit savoir faire quatre choses :

1. **Explorer** seul une pièce ou un appartement.
2. **Cartographier** en 2D et en 3D.
3. **Reconnaître des objets et les attraper**, avec la caméra de la pince.
4. **S'améliorer** : Hermes observe, corrige le code, le teste, puis le déploie.

Tout doit fonctionner de la même façon en simulation, en HIL et sur le robot.

## 2. L'architecture

```mermaid
flowchart TB
  H["Hermes (système 2)<br/>comprend, planifie, développe"]
  M["Bridge MCP<br/>accès complet à ROS"]
  subgraph S1["Système 1 (ROS 2)"]
    E["Exécutif<br/>missions et skills"]
    V["Superviseur<br/>démarre, surveille et relance les nœuds"]
    F["Fonctions<br/>SLAM, Nav2, vision, MoveIt"]
    R["Réflexes (C++)<br/>dernier maillon avant les moteurs"]
  end
  D["Pilotes réels ou Gazebo"]
  H <--> M
  M <--> E
  M <--> V
  M <--> F
  E --> F
  V --> F
  F --> R
  R --> D
  D -->|capteurs| F
  D -->|capteurs| R
```

| Partie | Rôle | Si elle tombe |
|---|---|---|
| **Hermes** | Décide quoi faire. Écrit et corrige le code. | Le robot peut finir sa mission si les mesures et les autorisations restent valides ; les réflexes continuent. |
| **Bridge MCP** | Donne à Hermes tout ROS : lire, publier, appeler, régler. | Même chose. |
| **Exécutif** | Enchaîne les étapes d'une mission et vérifie leur effet. | Plus de consigne : les réflexes arrêtent la base. |
| **Superviseur** | Démarre, surveille et relance tous les nœuds. | systemd le relance. Les réflexes continuent. |
| **Réflexes** | Arrêtent le robot en cas de danger. | Plus de consigne : le pilote doit arrêter les moteurs. Ce comportement est à démontrer sur la carte moteur. |

Le système 1 tient en **trois processus** : réflexes, superviseur, exécutif. Ils remplacent les sept nœuds actuels : arbitre, sentinelle, directeur, exécutif, serveur de skills, gestionnaire de capacités, moniteur de santé.

## 3. Ce qui disparaît

- Les portes G0 à G6, les niveaux T0 à T6, les classes A/B/C/D et les sprints S00 à S15.
- Les procédures V2 d’armement, PBIT et reprise ne sont pas des objectifs de développement en elles-mêmes. Ne retirer les protections qu’elles fournissent qu’une fois leurs fonctions reprises et démontrées dans l’architecture V3.
- Les prototypes cryptographiques 1-RTT et les mécanismes V2 redondants. Conserver les protections d’accès effectives tant que le nouveau chemin de commande n’est pas démontré.
- La séparation d'Hermes en trois agents aux droits différents. Il reste **un seul Hermes**.
- L'environnement isolé D1, le runner, les reçus, les paquets RESULT et DELIVERY, et les revues de revues.
- La liste blanche de poses du bras. MoveIt accepte toute pose atteignable et sans collision.
- Le pont entre domaines ROS. Le HIL n'en a plus besoin (§8).

On conserve **le domaine 28 pour le robot réel et le domaine 30 pour la simulation et le HIL**. Ces domaines séparent les flux ROS, mais ne constituent pas une isolation des actionneurs. Les modes `sim` et `hil` ne doivent disposer d’aucun chemin de commande vers les moteurs ou servos physiques.

## 4. Système 1 : les réflexes

**Un nœud C++, `s1_reflexes`. Il ne raisonne pas et ne dépend ni du réseau, ni d'Hermes, ni du superviseur.**

- Il est le seul à publier `/cmd_vel_safe`, et le pilote n'écoute que ce topic.
- Il réagit à l'arrivée d'une mesure, et au moins 50 fois par seconde.
- Il choisit la consigne active la plus prioritaire : manette, puis Hermes, puis Nav2, puis skills.
- **Principe : dégrader plutôt que figer.** Il ne bloque que le mouvement dangereux et se relâche seul quand la cause disparaît.

| Danger | Réaction | Fin |
|---|---|---|
| Obstacle dans la direction du mouvement | Annule seulement la composante qui s'en approche. Reculer, tourner ou s'écarter reste possible si la place est libre. | Seule |
| Consigne absente depuis 0,3 s | Vitesse nulle | Seule |
| LiDAR muet depuis 0,5 s | Vitesse nulle. Le bras reste utilisable. | Seule |
| IMU muette ou servo muet | Alerte ; mode lent seulement si le gabarit, le dégagement des capteurs et les conditions du mouvement sont établis. Sinon arrêt du mouvement concerné. | Sur données valides |
| Inclinaison supérieure à 12° | Base arrêtée, bras maintenu en position | Seule, sous 8° |
| Batterie sous 10,5 V pendant 2 s | Mission terminée, vitesse limitée à 0,1 m/s, alerte | Après recharge |
| Arrêt d'urgence (manette, voix, Hermes) | Tout s'arrête et reste arrêté | Sur ordre (§6) |

Le retour d’une mesure valide ne réexécute pas une ancienne consigne périmée. Un arrêt d’urgence reste verrouillé jusqu’à son relâchement autorisé. Une direction non observée n’est jamais réputée libre ; une translation combinée ou une rotation doit tenir compte du gabarit balayé par la base et le bras.

**Distance d'arrêt**, mesurée depuis le bord du gabarit du robot et non depuis le LiDAR : `d = 0,05 m + 0,35 s × vitesse`.
Cela donne 12 cm à 0,2 m/s et 17 cm à 0,35 m/s. Le 0,35 s est une valeur de départ, à remplacer par la mesure faite sur le robot.

**Exigences de rapidité et de fiabilité**

| Mesure | Cible |
|---|---|
| Mesure dangereuse reçue → consigne corrigée publiée | 20 ms au maximum, pendant 10 min avec SLAM, Nav2 et vision actifs |
| Consigne d'arrêt reçue → ordre envoyé à la carte moteur | 60 ms au maximum, sans rampe |
| Durée d'un cycle | 5 ms au maximum |
| Tests des réflexes | 100 % verts en simulation avant tout déploiement |

### Défauts à corriger d'abord

Constatés dans le dépôt GitHub public (`main`, `94eea8f`). La branche candidate du serveur n'est pas publiée : Hermes vérifie si elle en corrige déjà certains.

| N° | Défaut | Conséquence | Fichier |
|---|---|---|---|
| 1 | Un obstacle à moins de 15 cm devant annule **toute** consigne, même reculer ou tourner. | Le robot se fige devant un mur. | `thresholds.py`, `obstacle_stop` |
| 2 | Seul un cône de ±20° à l'avant est surveillé. | Aucune protection en latéral ni en arrière, alors que la base est mecanum. | `arbitrator.py`, `on_scan` |
| 3 | La distance est comptée depuis le LiDAR, placé 10,5 cm en avant du centre. | Une même valeur ne protège pas pareil devant et derrière. | `arbitrator.py`, URDF `laser_joint` |
| 4 | L'arrêt passe par la rampe : 4 messages depuis 0,2 m/s, 16 depuis 0,8 rad/s. | À 20 Hz, 0,2 s et 0,8 s perdues avant l'ordre d'arrêt complet. | `base_driver.py`, `cmd_scaling.py` |
| 5 | L'inclinaison est lue dans un champ que la carte ne remplit pas. | Elle vaut toujours 0° : le réflexe anti-bascule est inactif. | `arbitrator.py`, `_rpy` |
| 6 | Un scan vide à l'avant conserve l'ancienne distance. | Décision prise sur une mesure périmée. | `arbitrator.py`, `on_scan` |
| 7 | Si le pilote plante, la carte moteur garde la dernière vitesse reçue. | Le robot peut continuer à rouler. | `ros2-driver-node.service` |
| 8 | La manette et Nav2 publient tous deux sur `/cmd_vel`, avec la même priorité. | La manette ne reprend pas la main sur Nav2. | `clawbot_joy_teleop.py`, lancement Nav2 |

- **N° 5** : calculer l'inclinaison avec l'accéléromètre et le gyroscope.
- **N° 7** : ajouter au service un `ExecStopPost` qui envoie une vitesse nulle à la carte. Cela ne couvre pas un Jetson entièrement bloqué ni un arrêt électrique brutal. Vérifier le watchdog de la carte moteur et prévoir un moyen indépendant de couper l’entraînement avant les essais physiques avec mouvement. Ces vérifications ne bloquent pas le développement en simulation.

## 5. Système 1 : superviseur et exécutif

**Superviseur.** Il lance les nœuds par fonction : `base`, `lidar`, `slam`, `navigation`, `exploration`, `camera_3d`, `camera_pince`, `detection`, `bras`, `cartographie_3d`.
- Il les lance lui-même, donc de la même façon dans les trois modes. Sur le Jetson, systemd ne démarre plus que le pilote, les réflexes et le superviseur.
- Il surveille la cadence de chaque fonction, relance un nœud tombé et prévient Hermes après trois échecs.
- Il publie un seul état lisible : `/clawbot/state`.

**Exécutif.** Il exécute des missions composées de skills :

| Domaine | Skills |
|---|---|
| Base | `move_relative`, `rotate`, `navigate_to`, `stop` |
| Cartes | `explore`, `save_map`, `scan_3d` |
| Vision | `capture_image`, `detect_objects`, `locate_object` |
| Bras | `arm_pose`, `gripper`, `pick`, `place` |

- Un skill ne réussit que si son **effet est mesuré** : distance parcourue, carte enregistrée, objet tenu.
- Avant de rouler, le skill replie le bras. Si le repli échoue, il le signale. Le mode lent à 0,1 m/s n’est envisageable que si le gabarit et le dégagement des capteurs sont établis ; une position articulaire inconnue ou un LiDAR obstrué ne prouve pas que le déplacement est admissible.

> **Le blocage actuel du robot.** Aucun skill de base ne part si le bras n'est pas replié à ±5°. Or `arm_rest` échoue dès qu'un servo est muet, et le servo 3 renvoie `-1`. Le robot ne peut donc ni se replier ni rouler par une mission. De plus, `-1` tombe dans la tolérance 0 ± 5° : une panne peut passer pour un bras replié.

## 6. Hermes et le bridge MCP

**Hermes dispose des outils d’ingénierie** : terminal, Docker, Git, réseau et accès ROS. En exploitation, ses commandes passent par l’exécutif ou les entrées des réflexes ; il n’écrit pas directement dans les sorties des réflexes ou du pilote. Les changements de code, de paramètres protecteurs et de services matériels se font robot immobilisé, entraînement inhibé. Le bridge ne doit pas offrir un chemin parallèle aux actionneurs.

Un seul serveur MCP, `clawbot_mcp`, avec trois groupes d'outils :

| Groupe | Outils |
|---|---|
| Robot | `get_state`, `start_mission`, `mission_status`, `cancel_mission`, `stop`, `release_stop`, `get_image`, `get_map` |
| ROS | `topic_list`, `topic_read`, `topic_publish`, `service_call`, `action_send`, `param_get`, `param_set` |
| Nœuds | `node_start`, `node_stop`, `node_restart`, `node_logs` |

- `bridge_mcp`, `ros2_llm_bridge` et `ros2_llm_bridge_cpp` sont supprimés, avec leurs ports 8000 et 9090.
- **Attention à l'ordre** : `ros2-driver-node.service` exige aujourd'hui `ros2-hardware-service`. Retirer cette dépendance avant de supprimer le service.
- Hermes peut piloter la base directement par `/cmd_vel/hermes`. Les réflexes s'appliquent, comme pour la manette.
- **Seule réserve** : un arrêt d'urgence déclenché par une personne est relâché par une personne. Hermes relâche ceux qu'il a déclenchés.

Pour modifier le code, Hermes suit `AGENTS.md`.

## 7. Les fonctions du robot

### 7.1 Explorer et cartographier en 2D

- **SLAM** : `slam_toolbox`, avec les réglages actuels. C'est la seule source de `map → odom`.
- **Navigation** : Nav2, **en même temps** que le SLAM. Aujourd'hui les deux s'excluent (`conflicts` dans `capabilities.yaml`, `Conflicts=` dans les services), ce qui rend l'exploration impossible.
- **Exploration** : [`explore_lite`](https://github.com/robo-friends/m-explore-ros2), qui envoie le robot vers les zones inconnues.
- **Réutiliser une carte** : `slam_toolbox` en mode localisation. AMCL et `map_server` sont retirés.
- **Nav2** publie sur `/cmd_vel/nav`, et le planificateur accepte de traverser l'inconnu (`allow_unknown: true`).

**Réussi quand** le robot part d'une pièce inconnue, l'explore seul, enregistre la carte, puis revient à son départ à moins de 20 cm.

### 7.2 Cartographier en 3D

- **RTAB-Map** avec la caméra Astra (couleur et profondeur) et la position fournie par `slam_toolbox`. Il ne publie aucun repère. Le dossier `slam3d/` sert de base.
- L'Astra ne mesure rien à moins de **1,15 m** environ (mesuré le 11 novembre). Le robot doit donc filmer avec du recul.
- Résultat : un nuage de points coloré, exporté en `.ply` et visible dans RViz.

**Réussi quand** une pièce est reconstruite et que trois distances mesurées au mètre ruban sont retrouvées à 5 cm près.

### 7.3 Reconnaître et attraper un objet

La portée du bras est de 0,44 m et l'Astra est aveugle sous 1,15 m. La saisie se fait donc en deux temps :

1. **Repérer de loin** : YOLO sur l'Astra. L'objet est placé sur la carte grâce à la profondeur.
2. **S'approcher** : la base se place à environ 0,35 m de l'objet, puis s'arrête.
3. **Regarder de près** : le bras oriente la caméra de la pince, et YOLO retrouve l'objet.
4. **Mesurer la distance** : la caméra n'a pas de profondeur. La position vient du croisement entre l'axe de visée et la surface où l'objet est posé (sol ou table).
5. **Descendre en corrigeant** : le bras garde l'objet centré dans l'image jusqu'au contact.
6. **Fermer et vérifier** : la pince se bloque avant sa butée et l'objet monte avec elle.

À faire avant :
- **Réparer ou remplacer le servo 3.** Sans lui, pas de saisie réelle. La simulation n'attend pas.
- **Calibrer la caméra de la pince sur une mire.** Ses paramètres actuels sont une estimation, avec un champ très étroit d'environ 15°.
- **Vérifier la netteté à 10–15 cm.** L'essai du 11 novembre donnait une image inexploitable en pose d'approche. Si cela persiste, ajouter un petit capteur de distance sur la pince.

**Réussi quand** un cube de 3 à 4 cm posé au sol est attrapé 8 fois sur 10, en simulation puis sur le robot.

## 8. Simulation, HIL et robot réel

**Un seul fichier de lancement et trois modes.** Les nœuds, les topics et le code sont identiques. Seule change la source des capteurs et des moteurs.

| | `sim` | `hil` | `robot` |
|---|---|---|---|
| Capteurs et moteurs | Gazebo | Gazebo | réels |
| Système 1, SLAM, Nav2, vision, bras | station | **Jetson** | **Jetson** |
| Gazebo | station | station | non lancé |
| RViz | station | station | station |
| Domaine ROS | 30 | 30 | 28 |
| Horloge | simulée | simulée | réelle |
| Sert à | développer vite, sans robot | vérifier les nœuds du robot sur son vrai calculateur | utiliser le robot |

**HIL sans pont.** En mode `hil`, le Jetson ne lance aucun pilote matériel : ni base, ni LiDAR, ni caméras. Il rejoint Gazebo sur le domaine 30. Vérifier également l’inhibition indépendante des moteurs et des servos concernés ainsi que l’absence de relance automatique d’un pilote réel. L’arrêt d’un programme ou le seul domaine ROS ne prouve pas que les moteurs sont hors d’action. Utiliser un câble Ethernet, car les images saturent le Wi-Fi.

**Ce que Gazebo doit simuler**

| Élément | Exigence |
|---|---|
| Base | Déplacement mecanum complet : avant, latéral, rotation |
| LiDAR | 10 Hz, placé comme sur le robot |
| IMU | Mêmes champs que la vraie carte, donc sans orientation |
| Astra | Couleur et profondeur, avec la même zone aveugle sous 1,15 m |
| Caméra de pince | Même résolution et même champ étroit |
| Bras et pince | `gz_ros2_control`, avec les mêmes actions que le robot |
| Mondes | Un appartement à explorer ; une table et des objets à saisir |

- On garde **Gazebo Fortress** : il est [maintenu jusqu'en mai 2027](https://gazebosim.org/docs/all/releases), comme ROS 2 Humble.
- **Vitesse** : au moins 0,9 fois le temps réel. L'audit mesurait 0,48, ce qui divise par deux la cadence des capteurs et fausse le HIL. Première cause à traiter : le rendu bascule sur le processeur quand la version du pilote NVIDIA ne correspond plus. Utiliser `nvidia-container-toolkit` plutôt qu'une version écrite dans `.env`, et ne simuler les caméras que si une fonction les demande.
- Les délais des réflexes utilisent l'horloge du processeur, jamais l'horloge simulée.

**RViz.** Une seule configuration, `clawbot.rviz`, pour les trois modes : robot, repères, LiDAR, carte 2D, trajectoire, nuage 3D, images, objets détectés et état des réflexes.

Aujourd'hui le bras affiché est faux : `/joint_states` contient les **consignes** du bras, ou des zéros quand son contrôleur est arrêté. Il doit contenir les **angles mesurés** sur les servos. Un servo muet est signalé et n'est jamais remplacé par une valeur inventée.

## 9. Le dépôt

- **Une seule branche de référence**, `main`, publiée sur GitHub. Elle s'y arrête au 23 novembre, alors que le travail récent vit dans des branches locales du serveur.
- **Archiver les paquets de démonstration** Yahboom et `pkg_*` dans une branche `archive`. Cela retire 568 fichiers sur 1 542, dont le paquet qui ne compile pas (`KCFTracker`). Garder `yahboomcar_description`, dont l'URDF utilise les maillages.
- **Une seule commande**, `clawbot`, à créer :

```bash
clawbot sim              # Gazebo + tous les nœuds + RViz, sur la station
clawbot hil              # Gazebo sur la station, nœuds sur le Jetson
clawbot robot            # robot réel
clawbot rviz sim|robot   # RViz seul
clawbot test [paquet]    # compilation et tests dans la sandbox
clawbot deploy           # mise à jour du robot, avec retour arrière automatique
```

## 10. Le plan

Le plan détaillé, découpé en tâches `P<étape>-<n>` avec statuts, critères chiffrés et preuves, est **[`docs/PLAN.md`](PLAN.md)** : c'est lui qui fait foi. Ce §10 garde le but de chaque étape.

Sept étapes, **une seule ouverte à la fois**. Une étape est finie quand la démonstration fonctionne, pas quand un document est écrit. La réparation du servo 3 et les calibrations peuvent avancer en parallèle, car elles demandent tes mains.

**Situation rapportée sur `6b472be` (30/12/2026)** : 20 paquets compilent depuis un clone neuf ; `clawbot test` sort à 2 (quatre paquets hérités) et `clawbot sim` démarre sans déplacement de la base. L’étape 0 reste donc à terminer. Le backend cinématique `mecanum_kin`/`VelocityControl` avait déjà permis des déplacements dans Fortress avant la consolidation ; vérifier si ce chemin est encore présent avant d’attribuer toute la panne à `gz_ros2_control`. Le backend cinématique suffit pour les premiers tests de logique, pas pour qualifier la dynamique réelle des roues.

| Étape | Contenu | Démonstration de fin |
|---|---|---|
| **0. Dégeler** | `main` publié est `8d50b83` : on ne le déplace **jamais** en arrière. Le travail part de `feat/carto-prehension`. Archiver le reste. Créer la commande `clawbot`. Corriger les échecs de test hérités et rétablir la commande de base Gazebo. | Un clone neuf compile, les tests sortent à 0 et `clawbot sim` permet un déplacement virtuel mesuré puis un arrêt. |
| **1. Réflexes** | Nœud C++, 8 défauts corrigés, tests en simulation. | Le robot simulé s'arrête devant un mur, puis recule seul. |
| **2. Robot et HIL** | Mode `hil`, superviseur, `/joint_states` mesuré, RViz unique. | Même trajet en `sim` et `hil`, puis à la manette sur le robot après vérification des protections matérielles et en présence de l’opérateur. |
| **3. Exploration 2D** | SLAM et Nav2 ensemble, `explore_lite`. | Une pièce réelle cartographiée sans aide. |
| **4. Carte 3D** | RTAB-Map et export. | Le nuage de la pièce, juste à 5 cm près. |
| **5. Saisie** | Bras simulé, vision, `pick` et `place`, puis bras réel. | 8 cubes sur 10. |
| **6. Mission complète** | Hermes enchaîne le tout et retient ce qu'il a appris. | « Trouve la balle rouge et rapporte-la. » |

## 11. Que faire des 40 tickets actuels

Aucun ne porte sur le SLAM, la navigation, l'exploration, la 3D, la détection d'objets ou la saisie. 13 sont terminés. Voici les 27 autres :

- **Gardés (10)** : `T-L10-GOAL-LEASE`, `T-API-8000-FERMETURE` et `T-GESTIONNAIRE-MANIFESTE` (étapes 0 et 2) ; `T-IMU-GAZEBO-QUALIF-S1` (étape 1) ; `T-TF-FICTIVE` et `T-FRESHNESS-ROS` (étape 2) ; `T-T4-REPOSITIONNEMENT` (servo 3) ; `T-DEC10-GENERALISATION`, `T-STOWED-SIM` et `T-ARM-CAPACITY` (étape 5).
- **Fermés administrativement (17)** — remplacés par la V3, sans présumer que les défauts techniques sous-jacents sont résolus : `T-AUTORITE-SERVOCTRL`, `T-DEC09-TEMPS`, `T-AUTORITE-SIL`, `T-DELIV001-L03`, `T-AUTH-S1-ROS`, `T-L04-RACCORDEMENT`, `T-L05-RACCORDEMENT`, `T-CB040-SANTE-CAPACITES`, `T-L03-CORRECTIONS`, `T-ESTOP-TOPIC`, `T-L09-AUTH`, `T-L13-L14-OBSERVABILITE`, `T-SCOPE-RUNNER`, `T-L15-REVUE`, `T-D1-ENV-ISOLE`, `T-M1M2-V3`, `T-HIL-PONT-PIL`.
