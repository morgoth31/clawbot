# Clawbot X3 : cartographie 2D, scan 3D et préhension par YOLO + profondeur

Base : `v3-plan` @ `3ef6dde`. Correctifs : `correctifs-cartographie-prehension.patch`, 6 commits, 28 fichiers.
Rédigé le 2027-01-01.

## 1. Ce qui est acquis et ce qui ne l'est pas

Le code a été exécuté dans ROS 2 Humble, Gazebo Fortress 6.16, Nav2, RTAB-Map et MoveIt 2, sur un banc séparé. Pas sur votre poste, pas sur la Jetson, pas sur le robot.

| Brique | Avant | Après correctif (mesuré en simulation) |
|---|---|---|
| Rotation de la base simulée | 0 rad/s pour 0,3 demandé | 0,1 / 0,3 / 1,0 rad/s demandés et obtenus |
| Carte 2D autonome | inexistante | pièce de 6 × 6 m couverte en 90 s environ, 33,6 m² libres |
| Scan 3D | géométrie seule, TF en conflit | nuage coloré de 58 768 points, murs à 2 mm près en médiane, aucune TF publiée |
| YOLO + profondeur | non reliés | balle de 8 cm localisée à 6 mm près (YOLOv5s réel, score 0,72) |
| MoveIt simulé | tout état « en collision » | 4 mouvements sur 4, écart maximal 0,0095 rad |
| Saisie au sol | 0 possible | balle de 4 cm : 4 sur 5, puis 3 sur 3 avec une ouverture en 3 s |

**Pas encore démontré :**

- La chaîne complète d'un seul tenant (voir, s'approcher, saisir). Chaque brique a été prouvée séparément.
- Nav2 avec S1 dans la boucle. L'armement demande un jeton réservé à l'opérateur ; mon banc reliait `/cmd_vel/nav` directement aux roues.
- La saisie de pavés et de cylindres. Ils sont bien pris entre les mors, mais le contact maillage contre pavé écroule la vitesse de Gazebo et la levée n'aboutit pas.
- Tout ce qui concerne le robot réel.

## 2. Les défauts trouvés et leur correctif

### Commit 1 : simulation

| Fichier | Défaut | Correctif |
|---|---|---|
| `urdf/clawbot.urdf.xacro`, collision du châssis | La boîte descend à −0,0788 m, soit 2,8 mm **sous** les roues. Le robot glisse sur le ventre | Boîte arrêtée à −0,068 m |
| même fichier, macro `roue` | Le frottement par défaut annule les rotations lentes | `mu1 = mu2 = 0`, simulation seulement |
| même fichier, `grip_joint` | Pince posée exactement sur sa butée (0) : elle y reste collée, 1 ouverture sur 6 | Butée haute à 0,03 rad, simulation seulement. Résultat : 6 sur 6 |
| `clawbot_sim/clawbot_sim/mimic_pince.py` | Écoute `~/state`, obsolète, où `reference` est toujours vide. Et `table` n'est pas définie. **Cinq doigts sur six ne bougeaient jamais** | `~/controller_state` et lecture de `self._table` |
| `clawbot_sim/config/pont.yaml` | Les trois caméras écrivent sur le même `/camera_info` | Un topic par caméra |
| même fichier | `ignition-sensors` ≤ 6.8.1 publie fx = 277 pour la profondeur au lieu de 554 : positions fausses d'un facteur deux | La profondeur lit les intrinsèques de la couleur (mêmes pose, champ et taille). Corrigé en amont en 6.9.0 |

La pince n'est donc pas bloquée par une collision à la pose de transport, comme je l'avais supposé. Elle l'était à toutes les poses, dès qu'elle partait de zéro.

### Commit 2 : carte 2D

| Fichier | Défaut | Correctif |
|---|---|---|
| `launch/navigation.launch.py` | Nav2 sort sur `/cmd_vel`. Ni S1 ni l'arbitre ne lisent ce topic : **sur le robot, Nav2 ne peut pas faire rouler la base** | `launch/nav2_noyau.launch.py` : sortie sur `/cmd_vel/nav`, comportements de récupération compris |
| `services/clawbot-nav2.service`, `clawbot-slam.service` | Exclusifs, à raison : AMCL et SLAM publient tous deux `map → odom`. Mais aucune unité ne fait SLAM + Nav2 | `launch/exploration.launch.py` et `services/clawbot-exploration.service`, sans AMCL |
| `config/nav2_clawbot.yaml` | `allow_unknown: false` refuse les frontières | Surcharge `config/nav2_exploration.yaml`, pendant l'exploration seulement |
| `services/clawbot-slam.service` | Ignore `config/slam_toolbox_mapping.yaml` | `--params-file` vers ce fichier |
| `clawbot_sim/config/slam.yaml` | Réglages différents du robot (0,5 m contre 0,05 m) | Alignés, et verrouillés par un test |

Démarrer l'unité ne fait pas partir le robot : `explorer` vaut `false` par défaut.

### Commits 3 à 5 : 3D, perception, bras

- **`slam3d/launch/scan3d.launch.py`** remplace `slam3d.launch.py`, dont `icp_odometry` publiait `odom → base` en même temps que l'EKF. Le nouveau lit l'odométrie dans TF, recale avec le LiDAR et reprojette la profondeur dans la couleur sur le robot (`recaler:=true`).
- **`yolo_node`** : `image_topic` et `detections_topic` deviennent des paramètres, et `conf_min` est enfin appliqué.
- **`clawbot_perception`** (nouveau) : boîte YOLO + profondeur → position du **centre** de l'objet. Chaque refus porte un motif (`TROP_PRES`, `REPERES_DIFFERENTS`, `PROFONDEUR_DESYNCHRONISEE`…).
- **`clawbot_executive/saisie.py`** (nouveau) : calcul des angles pour cinq axes. `pick_ik` cherche une pose 6D qu'un bras à cinq axes ne peut pas tenir. Ici le lacet est imposé par l'objet, et seul le tangage est choisi.
- **SRDF** : trois paires de biellettes de la pince manquaient, d'où « tout est en collision ».
- **`move_group_sim.launch.py`** : argument `execution:=true`, `false` par défaut.

## 3. Ce que la géométrie impose

- **Objet** : 5 cm de large au plus. La pince s'ouvre à 5,8 cm. La balle de `mission.sdf` fait 8 cm : elle est **insaisissable**, il faut la remplacer par une balle de 4 cm.
- **Distance, objet de 4 cm**, depuis `base_link` :

| Support | Zone saisissable |
|---|---|
| Sol | 0,23 à 0,32 m |
| Support de 10 cm | 0,26 à 0,40 m (le plus favorable) |
| Table de 20 cm | 0,29 à 0,36 m |
| Table de 30 cm | aucune pour un objet bas |

- **Précision** : il reste 7 mm de jeu de chaque côté pour une balle de 4 cm.
- **Zone aveugle** : l'Astra ne voit rien à moins de 1,15 m. L'objet est donc mesuré à plus de 1,2 m, puis le robot parcourt environ 0,9 m sans le revoir en 3D. Pour rester dans 7 mm, l'odométrie devrait être juste à 0,8 % près, ce qui n'a jamais été démontré sur ce robot. Il faut une seconde mesure.
- **Masquage** : bras levé, il cache le centre de l'image. La recherche se fait en pose de transport.

D'où une saisie en deux mesures :

1. **Astra**, objet entre 1,2 et 2 m. Le robot avance jusqu'à 0,55 m de l'objet.
2. **Caméra du poignet**, objet à 0,55 m, vu de 28 à 50 cm. C'est la plage où son image était nette en novembre (environ 40 cm). Correction du cap, avance finale de 0,25 m, saisie.

## 4. Plan, dans l'ordre

Chaque étape s'arrête si son critère n'est pas tenu.

### Étape 1 : simulation, pièce par pièce

| # | Travail | Critère |
|---|---|---|
| 1.1 | Pousser le travail local de Hermes, appliquer la série | Mêmes échecs de tests qu'avant, aucun nouveau |
| 1.2 | Rotation | ±5 % à 0,1, 0,3 et 1,0 rad/s |
| 1.3 | Exploration **avec S1**, jeton posé par vous | 5 sur 5, au moins 95 % de la surface libre, aucun contact |
| 1.4 | Scan 3D pendant l'exploration, `astra_portee_min:=1.15` | Murs à moins de 3 cm, une seule source pour chaque TF |
| 1.5 | YOLO + `localisateur_3d`, balle de 4 cm | Erreur inférieure à 1,5 cm entre 1,2 et 1,8 m, 20 mesures |
| 1.6 | Saisie, base déjà placée, par MoveIt | 9 sur 10 |

### Étape 2 : les skills qui manquent

`navigate_to` et `save_map` existent mais refusent toujours. `detect_objects` ignore son paramètre `camera`.

| Skill | Rôle |
|---|---|
| `navigate_to` | Vrai client `NavigateToPose`, annulable, avec le motif d'échec |
| `save_map` | Enregistre la carte et la pose de départ |
| `explore` | Lance l'explorateur, attend `/explore/status`, revient au départ lui-même |
| `scan_3d` | Lance le scan, tourne par paliers, exporte un `.ply` |
| `pick` | Voir ci-dessous |
| `place` | Inverse de `pick`, après lui |

Étapes de `pick` et codes d'échec :

1. Bras en transport, chercher : `OBJET_NON_VU`
2. Cinq mesures concordantes : `MESURE_INSTABLE`
3. Aller à 0,55 m, puis seconde mesure : `OBJET_PERDU`
4. Avancer dans la zone saisissable, appeler `planifier()` : motif rendu par la fonction
5. Ouvrir (3 s), approche, descente
6. Fermer. **L'arrêt avant la consigne est le succès** : −0,73 rad obtenu pour −0,61 visé. Consigne atteinte : `PINCE_VIDE`
7. Lever, vérifier que la pince n'a pas bougé : `OBJET_LACHE`

**Critère : 8 saisies complètes sur 10 en simulation**, de la recherche à la levée.

### Étape 3 : mesures sur le robot, sans rouler

| # | Mesure | Pourquoi |
|---|---|---|
| 3.1 | Hauteur du sol sous `base_link` | Le modèle dit 7,6 cm, la mesure de novembre 6,4 cm. 12 mm d'écart suffisent à planter les doigts dans le sol |
| 3.2 | Damier devant l'Astra (couleur) et la caméra du poignet | Distorsion nulle ou inconnue ; focale du poignet estimée entre 700 et 2 400 px |
| 3.3 | Recalage profondeur vers couleur | Les deux flux ont des repères différents |
| 3.4 | Netteté du poignet à 20, 30, 40 et 50 cm | Décide si la seconde mesure est possible |
| 3.5 | Zéros mécaniques des servos 3 et 4 | Écart de 77 mm en hauteur entre modèle et mesure |

Si 3.4 échoue, la solution est un capteur de distance à courte portée (type VL53L1X) sur la pince. Aucun réglage logiciel ne rend nette une optique à focale fixe.

### Étape 4 : le robot

| # | Travail | Critère |
|---|---|---|
| 4.1 | Permis de mouvement permanent (`/safety/reflex_permit`) | Aujourd'hui seule une dérogation de 120 s autorise le mouvement. **Bloque tout le reste** |
| 4.2 | Nav2 sur carte connue | 5 allers-retours, arrivée à moins de 15 cm |
| 4.3 | Exploration surveillée, arrêt d'urgence en main | Carte fermée, murs non dédoublés |
| 4.4 | Scan 3D | Cotes de la pièce à moins de 5 cm |
| 4.5 | Saisie, objet posé à la main dans la zone | 8 sur 10 |
| 4.6 | Saisie complète | 6 sur 10, puis on améliore |

## 5. Ce que vous devez décider

1. **Sudoers.** Une capacité `exploration` pilotable par Hermes oblige à modifier `deploy/sudoers/clawbot-capabilities`. Je l'ai laissée hors du patch. Sans elle, vous démarrez l'unité à la main.
2. **SRDF partagé.** Les trois exemptions concernent aussi le robot réel. Elles portent sur des pièces liées mécaniquement ; aucune protection entre la pince et le bras n'est retirée.
3. **Objet de démonstration.** Je propose une balle orange de 4 cm, sur un support de 10 cm.

## 6. Prompt pour Hermes

```text
Objectif : intégrer la série « correctifs-cartographie-prehension.patch » (6 commits, base v3-plan @ 3ef6dde), puis dérouler l'étape 1 du plan, en SIMULATION seulement.

RÈGLES
- Domaine 30, ROS_LOCALHOST_ONLY=1. Aucun accès au domaine 28, aucun déploiement, aucun sudo, aucun merge vers main.
- Une étape dont le critère n'est pas tenu : tu t'arrêtes et tu rapportes. Tu ne changes ni seuil, ni tolérance, ni critère pour passer.
- Tu ne crées pas le jeton d'armement de S1 : tu me le demandes.
- Chaque chiffre rapporté vient avec la commande et le chemin du journal.

A. INTÉGRATION
1. Pousse d'abord ton travail local sur sa propre branche (phase2/demarrage-gazebo, feat/rendu-gpu, campagne/sil-2027-01-01). STOP si un fichier contient un secret.
2. Crée feat/carto-prehension depuis cette branche. Lance les tests et garde la liste des échecs.
3. git am --3way correctifs-cartographie-prehension.patch
   En cas de conflit, garde tes correctifs de démarrage Gazebo et les miens ; montre-moi le diff résolu.
4. Relance les tests. Critère : aucun échec nouveau.
5. Ajoute à l'image clawbot/lab-desktop : ros-humble-rtabmap-ros et ros-humble-depth-image-proc. Compile explore_lite depuis github.com/robo-friends/m-explore-ros2, commit 28efc325a1c8e2b43463656a99fe7b88af0efafe (absent d'apt pour Humble).
6. Note la version de libignition-sensors6. Avant 6.9.0, le contournement de la focale dans pont.yaml est obligatoire.

B. VÉRIFICATIONS
7. Rotation : 10 s à 0,1, 0,3 puis 1,0 rad/s, vitesse lue sur /odom. Critère ±5 %.
8. Caméras : fx doit valoir 554 (±1) sur /camera/color/camera_info ET /camera/depth/camera_info, frame_id astra_optical_frame.
9. Pince : depuis 0, ouvrir à -0,8 puis refermer à 0, trajectoires de 3 s, à trois poses du bras dont transport. Vérifie que les SIX articulations bougent dans /joint_states. Critère 10/10.
10. MoveIt : move_group_sim.launch.py execution:=true, quatre buts articulaires issus de saisie.planifier(). Critère : code 1, écart < 0,02 rad.

C. CHAÎNES
11. Exploration avec S1 : launch/exploration.launch.py use_sim_time:=true explorer:=true. Ne lance pas un second SLAM. Cinq essais. Rapporte surface, durée, contacts. STOP avant de commencer : je pose le jeton.
12. Scan 3D pendant une exploration : scan3d.launch.py use_sim_time:=true recaler:=false, modèle généré avec astra_portee_min:=1.15. Câble cet argument dans generer_modele.py. Vérifie que scan3d n'apparaît pas parmi les éditeurs de /tf. Exporte le .ply avec rtabmap-export.
13. YOLO + 3D : remplace la balle de 8 cm de mission.sdf par une balle de 4 cm. Lance yolo_node avec image_topic:=/camera/color/image_raw et detections_topic:=/perception/astra/detections, puis localisateur_3d. Bras en pose de transport. 20 mesures entre 1,2 et 1,8 m, erreur par rapport à la pose Gazebo.
14. Saisie : base déjà placée, balle à 0,23-0,32 m au sol. Transforme toujours la cible dans base_link juste avant de planifier : la base simulée glisse de quelques dixièmes de millimètre à chaque geste. Le code -4 du contrôleur à la fermeture est NORMAL quand l'objet arrête les mors. Critère 9/10.

D. RAPPORT
15. Un tableau : étape, critère, mesure, verdict, journal. Puis les écarts et ce que tu n'as pas pu vérifier. STOP. Les skills de l'étape 2 commencent après mon accord.
```
