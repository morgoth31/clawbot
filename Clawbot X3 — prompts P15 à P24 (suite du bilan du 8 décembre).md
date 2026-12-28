# Clawbot X3 — prompts P15 à P24 (suite du bilan du 8 décembre)

Dec 8, 2026 · @ClubNumerique\_IRT

## Mode d'emploi

Dix prompts à faire exécuter par Hermes dans l'ordre P15 → P24 : ils suivent les priorités du bilan du 8 décembre (rendre le robot actionnable, puis autonome, puis cohérent) et prolongent la feuille de route P01–P14 et les correctifs C01–C05a. Pour chaque prompt, coller d'abord le **bloc commun** (section suivante), puis le prompt.

Une exception à l'ordre du bilan : la sauvegarde de la carte passe en premier (P15). La carte du 24/11 n'existe qu'en mémoire depuis deux semaines ; un redémarrage la perd, et P20 en dépend.

| Prompt | Objectif | Essai physique | Accord opérateur requis |
| --- | --- | --- | --- |
| P15 | Sauver la carte courante et la rendre rechargeable | Redémarrage de SLAM, robot immobile | Redémarrer `clawbot-slam` |
| P16 | Réparer santé, tension et catalogue MCP ; un seul nom de nœud par transport | Aucun (lecture seule en domaine 28) | Non |
| P17 | Manette réappairée, calibrée, absence détectée | Téléop sur cales puis au sol | Appairage, calibration, essai |
| P18 | Bras piloté par le gestionnaire de capacités, pose de repos restaurée | Trajectoire HW-ARM-001, poses home/ready | REQ-ARM-003/004, tout mouvement |
| P19 | Primitive MCP de déplacement borné de la base | Avance, latéral, rotation, arrêt sur obstacle | Bornes (SAFETY), essais |
| P20 | Nav2 sur la carte P15, waypoints recalés | 3 waypoints, annulation, retour SLAM | Positions, arrêt SLAM, essais |
| P21 | Un seul éditeur sur la caméra couleur | Contrôle d'image et de cadence | Arrêt du processus manuel |
| P22 | Détection YOLO qualifiée ; caméra poignet traitée | Objets posés dans la pièce | Non |
| P23 | Noms de skills et raisons « indisponible » alignés entre MCP et directeur | LED, buzzer, sentinel | Non (aucun mouvement) |
| P24 | Nettoyage, docs sur le réseau, redémarrage complet, nouveau bilan | Reboot complet | Reboot |

&#91;embedded content: dépendances entre prompts · P15 à P24\]

P17 et P21 ne dépendent de rien : ils peuvent être avancés si une séance robot se libère.

Deux décisions sont à prendre avant de lancer P18 : approuver (ou amender) REQ-ARM-003 et REQ-ARM-004, en `draft` depuis P13, et prévoir une séance où le robot peut bouger sous surveillance. P17 demande la manette en main pour l'appairage et la calibration.

Après P24, les fonctions déjà souhaitées restent à planifier : saisie d'objets avec MoveIt2, SLAM 3D, suivi dans RViz depuis le réseau local, simulation Gazebo.

## Bloc commun

À coller en tête de chaque prompt. Il reprend les règles déjà en vigueur dans le dépôt (`deploy/README.md`, `requirements/README.md`, skills `clawbot-dev-cycle` et `clawbot-deploy`) pour qu'Hermes ne les réinvente pas à chaque fois.

```text
CONTEXTE
Robot Clawbot X3 (Rosmaster X3 Plus, Jetson, ROS 2 Humble, ROS_DOMAIN_ID=28).
Production : /home/jetson/clawbot, détachée sur prod-20261123-c05a-rel.
Diagnostic de référence : bilan lecture seule du 2026-12-08 (BILAN.md + instantane/).
Les constats cités dans ce prompt viennent de ce bilan : revérifie-les avant d'agir.

RÈGLES
1. Cycle clawbot-dev-cycle : exigence dans requirements/<DOMAINE>.yaml (prochain numéro
   libre, jamais réutilisé, champ prompt: PNN) -> test qui échoue, prouvé -> code ->
   tests verts -> scripts/check.sh -> déploiement par clawbot-deploy uniquement.
2. Développement seulement dans /home/jetson/clawbot-dev, branche créée depuis main,
   nommée <feat|fix>/REQ-<DOM>-<NNN>-<sujet>, étiquette rel-PNN après acceptation.
   Aucun git, colcon build ni édition dans /home/jetson/clawbot hors clawbot-deploy.
3. Intégration en domaine 99. Domaine 28 : lecture seule sauf essai autorisé.
4. Exigence safety: true (mouvement, arrêt, bras, arbitre, bornes) : reste draft
   jusqu'à approbation explicite de l'opérateur (approved_by: "<nom> <date>").
   Pas de réponse = pas d'accord : arrête-toi et écris-le en tête du rapport.
5. Aucun mouvement physique (base, bras, pince) sans accord de l'opérateur donné pour
   cet essai précis, robot surveillé, arrêt d'urgence à portée.
6. Mesure avant d'affirmer : chaque constat est remesuré au début (commande + sortie).
   Un constat qui ne se reproduit pas est signalé, pas "corrigé".
7. Ne jamais augmenter requirements/.untraced_baseline, ne jamais désactiver ou marquer
   xfail un test pour faire passer check.sh.
8. Rien en production ne doit dépendre d'un fichier de /home/jetson/clawbot-dev.
   Tout processus lancé à la main pour un essai est arrêté à la fin.
9. Si une étape demande l'opérateur : prépare tout, pose la question en une phrase
   (ce que tu vas faire, ce qu'il doit faire, le risque), puis attends.

LIVRABLES
- deploy/journal/AAAA-MM-JJ_pNN_rapport.md au format du rapport P13 : point bloquant
  en tête ; tableau Vérifications (commande | code | sortie) ; preuves rouges ;
  constats avant/après mesurés ; exigences créées et statut ; essai physique
  (tests/hardware/HW-*.md) et résultat ; procédure de retour arrière.
- Après déploiement : smoke_check.sh sort 0, cadences de référence tenues
  (/scan ~10 Hz, /odom 10 Hz, /cmd_vel_safe ~20 Hz avec 1 seul éditeur),
  systemctl --failed sans unité du robot.
- Réponse finale à l'opérateur : 5 lignes au plus (fait, mesuré, en attente de lui).
```

## P15 — Sauver la carte et la rendre rechargeable

Premier prompt parce qu'il protège deux semaines de cartographie et ne bouge rien ; le seul geste risqué (redémarrer SLAM) vient après la preuve que la sauvegarde est complète.

```text
P15 — Carte courante : sauvegarde immédiate, puis persistance

CONSTAT (bilan 2026-12-08)
- clawbot-slam tourne depuis le 24/11 00:50. Carte en mémoire : 169 x 87 cellules à
  0,05 m (8,5 x 4,4 m), origine (-1,23 ; -2,34), 38,8 % connus, 482 occupées, 19 isolées.
- maps/ ne contient que des cartes de test du 10/11. waypoints.yaml référence
  test_cartographie_apres_deplacement (177 x 80, origine -0,78 ; -2,67).
- Un redémarrage de SLAM ou du robot perd tout le travail de cartographie.

OBJECTIF
La carte de travail existe sur disque, sous une forme que SLAM et Nav2 savent recharger,
et le prochain redémarrage ne perd plus rien.

TRAVAIL
1. Sans arrêter SLAM : sérialiser la carte (slam_toolbox serialize_map -> .posegraph
   + .data) ET l'exporter en occupancy grid (map_saver -> .pgm + .yaml), sous un nom
   daté, par ex. maison_20261208. Copie de sécurité hors dépôt (~/clawbot_maps/).
2. Prouver l'identité : recalculer sur le .pgm/.yaml les mêmes métriques que
   carte_live2.txt (dimensions, origine, % connus, occupées, isolées). Écart toléré :
   une cellule. Sinon : arrêt, rien d'autre ne se fait.
3. Exigences (OPS ou PERC) : la carte de référence est versionnée et chargeable ;
   SLAM peut repartir de la carte sérialisée ; une sauvegarde peut être déclenchée
   sans arrêter SLAM (service ou outil MCP save_map, non moteur) ; politique de
   rétention (combien de cartes, où, quelle taille dans git).
4. Tests : chargement du .yaml (résolution, origine, fichier image présent) ; la
   configuration slam_toolbox pointe vers la carte sérialisée si elle existe ;
   l'outil de sauvegarde produit des fichiers valides (domaine 99, carte simulée).
5. Déploiement par clawbot-deploy.

ESSAI (accord opérateur, robot immobile)
Redémarrer clawbot-slam, vérifier que /map est rechargé avec les mêmes métriques et
que la TF map -> odom est republiée. Ne le faire qu'après l'étape 2 réussie.

ACCEPTATION
- maps/<nom>.pgm/.yaml versionnés + .posegraph/.data sauvegardés, métriques identiques.
- Après redémarrage de SLAM : même carte, chaîne TF complète (map -> ... -> laser_link).
- Sauvegarde à chaud documentée et testée.

HORS PÉRIMÈTRE
Waypoints et Nav2 (P20).
```

## P16 — MCP : santé, tension, catalogue et noms de nœuds

Sans risque moteur, et c'est ce qui rend Hermes capable de voir l'état du robot avant qu'on lui donne les primitives de mouvement (P19, P20). Le dépôt contient deux serveurs MCP (`bridge_mcp/` et `clawbot_mcp/`) : le prompt demande d'établir lequel sert quel transport avant de corriger.

```text
P16 — MCP : diagnostics, tension, catalogue de waypoints, nœuds uniques

CONSTAT (bilan 2026-12-08)
- health_monitor publie /clawbot/health en clawbot_interfaces/RobotHealth (niveau 1,
  seul défaut : poignet SLOW). clawbot_mcp/serveur.py:85 s'y abonne en std_msgs/String.
  Résultat : l'outil diagnostics répond « aucun rapport de sante disponible », en stdio
  comme en HTTP.
- La tension (/voltage, 11,8-11,9 V à 10 Hz) est dans RobotHealth mais pas exposée.
- capabilities renvoie waypoints {} et « ImportError: cannot import name 'waypoints'
  from 'clawbot_director' » : le serveur stdio d'Hermes tourne avec
  PYTHONPATH=/home/jetson/clawbot, qui masque le paquet installé par le dossier source
  du même nom. Le même import réussit avec l'environnement de production.
- Deux nœuds /clawbot_mcp_server en domaine 28 (stdio d'Hermes + unité HTTP
  192.168.1.47:8090) : services et paramètres de ce nom sont ambigus.

TRAVAIL
0. Cartographier : quel code (bridge_mcp/ ou clawbot_mcp/) sert le stdio d'Hermes,
   lequel sert l'unité HTTP, et la commande exacte de lancement du stdio (config
   Hermes). Si deux implémentations vivent, corriger les deux ou en retirer une
   (décision écrite dans le rapport, pas implicite).
1. Exigences MCP/HEALTH : diagnostics lit RobotHealth (niveau, défauts, âge du message)
   et expose la tension avec son âge ; un rapport plus vieux qu'un seuil est signalé
   périmé, jamais présenté comme frais ; le lancement stdio utilise l'environnement de
   production (install/setup.bash), sans PYTHONPATH vers un arbre source ; chaque
   transport a un nom de nœud distinct (ex. clawbot_mcp_stdio / clawbot_mcp_http).
2. Tests rouges d'abord : faux RobotHealth -> diagnostics renvoie niveau/défauts/tension ;
   import de clawbot_director.waypoints dans l'environnement exact du stdio ;
   absence de nom de nœud en double (domaine 99, les deux transports lancés).
3. Corriger, check.sh, déployer. La config Hermes est hors dépôt : la modifier par
   l'étape prévue de clawbot-deploy, en sauvegardant l'ancienne.

VALIDATION (domaine 28, lecture seule)
- diagnostics via stdio ET via HTTP : niveau 1, défaut poignet SLOW, tension ~11,8 V,
  âge < 2 s.
- capabilities : 3 waypoints (ouest, centre, est), aucune ImportError.
- ros2 node list : aucun nom en double. Journal HTTP : POST /mcp toujours 200.

HORS PÉRIMÈTRE
Primitives de mouvement (P19), recalage des waypoints (P20), noms de skills (P23).
```

## P17 — Manette : appairage, calibration, absence visible

La manette est le seul moyen de reprendre la main sur la base sans passer par Hermes. Le défaut de fond n'est pas l'appairage perdu : c'est qu'une unité « active » sans manette ni message dans son journal ressemble à une unité saine.

```text
P17 — Manette Bluetooth : réappairage, calibration, détection d'absence

CONSTAT
- Bilan 2026-12-08 : clawbot-joy-teleop active, js_joy_source déclare /joy, mais
  /dev/input/js0 absent, aucun message /joy en 8 s, journal de l'unité vide.
  Adaptateur Bluetooth présent (Realtek 0bda:c822, btusb).
- Rapport C05a (2026-11-23) : après correction du sourçage, /joy publiait à 19,1 Hz
  (6 axes, 14 boutons) mais le téléop refusait de démarrer : « axe 'stick_droit_x' :
  débattement 0.00 — axe jamais balayé, refaire la calibration ».

TRAVAIL
1. Diagnostic : bluetoothctl (paired / trusted / connected) pour la manette ; noter
   depuis quand elle est absente si le journal système le dit.
2. OPÉRATEUR : lui demander de mettre la manette en mode appairage. Appairer, trust,
   connecter ; vérifier /dev/input/jsN. Proposer une règle udev qui donne un nom stable
   (ex. /dev/input/clawbot_joy) si le numéro change d'une connexion à l'autre.
3. OPÉRATEUR : refaire la calibration prévue par config/manette.yaml (balayage de chaque
   axe). Le garde-fou de débattement doit passer sans être assoupli.
4. Exigences OPS/HEALTH : manette absente => message dans le journal à intervalle
   régulier et défaut visible dans RobotHealth (donc dans diagnostics MCP) ; reconnexion
   reprise sans redémarrer l'unité ; perte de la manette pendant la conduite => consigne
   téléop nulle (safety: true si nouvelle, donc approbation opérateur).
5. Tests rouges : device absent -> défaut publié ; device qui disparaît -> /cmd_vel/teleop
   à zéro ; device qui revient -> /joy repris (faux device en domaine 99).

ESSAI PHYSIQUE (accord opérateur)
a. Robot sur cales, roues dans le vide : chaque commande (avant, latéral, rotation),
   bouton homme-mort relâché => arrêt, mesure du délai sur /cmd_vel_safe.
b. Au sol, vitesse minimale, zone dégagée : même séquence ; extinction de la manette
   en mouvement => arrêt et défaut santé ; rallumage => reprise sans redémarrage.
Consigner dans un tests/hardware/HW-*.md (nouveau ou existant).

ACCEPTATION
/joy à la cadence mesurée en C05a ; téléop démarré sans refus ; chaîne
/joy -> /cmd_vel/teleop -> arbitre -> /cmd_vel_safe vérifiée, toujours 1 seul éditeur
sur /cmd_vel_safe ; absence et reconnexion prouvées.
```

## P18 — Bras : capacité gérée, pose de repos restaurée

P18 vient avant le déplacement borné parce que le bras bloque la base : avec les joints 4 et 5 hors tolérance, `config/preconditions.yaml` refuse tout skill qui déplace la base. P13 avait livré le serveur de trajectoire et la capacité `arm` ; ce qui manque, c'est la mise en service propre et les validations laissées en attente.

```text
P18 — Bras : stack manuel retiré, capacité arm par le gestionnaire, pose de repos

PRÉALABLE (bloquant)
REQ-ARM-003 et REQ-ARM-004 sont en draft depuis P13 (rapport
deploy/journal/2026-11-22_p13_rapport.md §6.1). Présente leurs énoncés à l'opérateur et
obtiens son approbation avant toute autre étape. Sans réponse : arrêt.

CONSTAT (bilan 2026-12-08)
- MoveIt tourne depuis le 24/11 01:42, lancé à la main, avec un arm_state_bridge pris
  dans /home/jetson/clawbot-dev (script non suivi). Ne survit pas à un reboot.
- /arm_controller/follow_joint_trajectory et /grip_controller/follow_joint_trajectory :
  0 serveur d'action. /execute_trajectory : 2 serveurs annoncés pour 1 seul move_group.
  => planification possible, exécution impossible.
- clawbot-arm-controller.service : linked, inactive. clawbot-move-group.service : static,
  inactive, clé StartLimitIntervalSec placée en section [Service] (invalide).
- /arm/servo_angles = [90,180,0,9,42,145] contre la référence validée
  [90,180,0,0,90,149] : joint 4 à +9°, joint 5 à -48°, hors tolérance ±5°.

TRAVAIL
1. Inventaire du stack manuel (ps, ros2 node list, ros2 action info). Lire
   arm_state_bridge : si sa fonction est nécessaire, l'intégrer au dépôt comme nœud
   suivi, testé, lancé par une unité ; sinon, l'écrire et le retirer.
2. Exigence OPS : toutes les unités de services/ passent systemd-analyze verify sans
   avertissement ; test ajouté à check.sh. Corriger clawbot-move-group.service.
3. Exigence ARM (safety: true) : au démarrage, le serveur de trajectoire n'envoie
   aucune consigne aux servos avant un objectif reçu. Test rouge d'abord.
4. OPÉRATEUR : arrêter le stack manuel (le bras doit rester en place, le vérifier sur
   /arm/servo_angles), puis « set arm true » par le gestionnaire de capacités.
   Vérifier : 1 serveur par action, /execute_trajectory à 1 serveur. S'il en reste 2,
   documenter (découverte DDS périmée probable) et laisser le nettoyage à P24.
5. OPÉRATEUR, robot surveillé : ramener le bras à [90,180,0,0,90,149] par le skill de
   pose nommée, vitesse lente. Vérifier que les préconditions de déplacement passent
   (appel à blanc, sans mouvement de base).
6. OPÉRATEUR : dérouler tests/hardware/HW-ARM-001.md et faire valider les poses home et
   ready proposées en P13 (deploy/journal/2026-11-22_p13_poses_proposees.md).
7. Vérifier que rien ne dépend encore de /home/jetson/clawbot-dev.

ACCEPTATION
- Stack manuel arrêté ; bras démarré et arrêté uniquement par le gestionnaire.
- Serveurs d'action présents, trajectoire HW-ARM-001 exécutée, pose de repos dans la
  tolérance, préconditions de déplacement satisfaites.
- REQ-ARM-003/004 approuvées et vérifiées ; poses home/ready validées ou rejetées par écrit.
- Après redémarrage du gestionnaire, la capacité arm revient à l'état attendu (non
  always_on), sans processus manuel.

HORS PÉRIMÈTRE
Saisie d'objet (grasp_object), qui dépend de la détection (P22).
```

## P19 — Déplacement borné de la base par MCP

Aujourd'hui Hermes n'a aucun chemin pour bouger la base. Le prompt ne fixe pas les bornes chiffrées : Hermes les propose avec leur justification dans une exigence SAFETY, et c'est toi qui les approuves.

```text
P19 — Primitives move_relative et rotate, bornées, via directeur et arbitre

CONSTAT (bilan 2026-12-08)
- bridge_mcp/cli_move.py absent ; l'outil move_base n'apparaît pas dans capabilities.
  Il n'existe plus aucun chemin MCP pour déplacer la base.
- navigate_to existe côté directeur mais dépend de Nav2, arrêté (P20).
- Prérequis : P16 (diagnostics fiables) et P18 (bras en pose de repos).

OBJECTIF
Hermes peut demander « avance de d mètres », « décale-toi latéralement » (mecanum) ou
« tourne de θ », et rien d'autre : distance, vitesse, durée bornées, refus avant tout
effet si une borne ou une précondition n'est pas respectée.

TRAVAIL
1. Exigences EXEC/MCP/SAFETY (safety: true pour les bornes et les arrêts) :
   - skills move_relative(dx, dy) et rotate(dtheta) dans le registre du directeur,
     exposés par MCP (liste blanche, capabilities) ;
   - consigne publiée sur une source de l'arbitre, jamais directement sur /cmd_vel_safe ;
   - boucle fermée sur /odom (EKF), tolérance d'arrivée déclarée ;
   - bornes : distance max par appel, vitesse linéaire et angulaire max, durée max ;
     valeurs PROPOSÉES par toi avec leur justification, approuvées par l'opérateur ;
   - arrêt (consigne nulle) sur : safety/state différent de OK, timeout, annulation,
     odométrie périmée, perte de la session MCP ;
   - préconditions de config/preconditions.yaml appliquées (bras replié).
2. Aligner le nom avec la décision de P23 si elle est déjà prise (move_base vs
   move_relative) ; sinon, noter le choix pour P23.
3. Tests rouges d'abord : arguments hors bornes refusés sans publication ; arrivée dans
   la tolérance (simulation clawbot_sim ou fausse odométrie, domaine 99) ; timeout ;
   annulation ; safety non OK ; bras hors bande ; odométrie figée.

ESSAI PHYSIQUE (accord opérateur, zone dégagée, arrêt d'urgence à portée)
- 3 essais par primitive : avance 0,3 m, latéral 0,3 m, rotation 90°. Mesurer l'écart
  au mètre ruban / rapporteur ET sur /odom.
- Obstacle posé devant pendant l'avance : l'arbitre arrête la base.
- Annulation depuis Hermes en cours de mouvement : arrêt.
- Appel avec une borne dépassée : refus, aucun mouvement.
Consigner dans tests/hardware/HW-EXEC-00x.md.

ACCEPTATION
Primitives visibles dans capabilities ; bornes approuvées et testées ; écarts mesurés
dans la tolérance déclarée ; 1 seul éditeur sur /cmd_vel_safe pendant tous les essais.
```

## P20 — Navigation sur la carte sauvegardée

Les coordonnées des waypoints actuels sont exprimées dans le repère de la carte du 10/11 ; la carte du 24/11 a une autre origine, donc les recopier telles quelles serait faux. Le prompt fait proposer les nouvelles positions sur une image, que tu valides.

```text
P20 — Nav2 sur la carte P15, waypoints recalés, bascule SLAM <-> navigation

CONSTAT (bilan 2026-12-08)
- clawbot-nav2 inactive (Conflicts avec SLAM) ; aucune action /navigate_to_pose ;
  aucun processus Nav2/AMCL.
- config/waypoints.yaml : carte test_cartographie_apres_deplacement (10/11, 177 x 80,
  origine -0,78 ; -2,67). Waypoints ouest (1,5 ; -0,3), centre (2,5 ; 0),
  est (5,3 ; 0,48 rad) non revalidés sur la carte du 24/11 (origine -1,23 ; -2,34).
- Prérequis : P15 (carte sur disque), P16 (catalogue importable), P18 (bras replié).

TRAVAIL
1. Pointer waypoints.yaml et la config Nav2 (config/nav2_clawbot.yaml, map_server) vers
   la carte de P15.
2. Proposer une position pour chaque waypoint dans le repère de la nouvelle carte, avec
   les contrôles existants de test_waypoints.py (cellule libre, dégagement >= 0,40 m,
   même composante connexe à >= 0,30 m). Produire un PNG de la carte avec les trois
   points et leur nom. OPÉRATEUR : valide les positions sur l'image (et, si besoin, en
   indiquant le lieu réel correspondant).
3. Exigences EXEC/CAPA : bascule slam -> nav2 par le gestionnaire de capacités, qui
   vérifie d'abord qu'une sauvegarde récente de la carte existe (P15) ; retour nav2 ->
   slam sans perte ; pose initiale fournie par un moyen documenté (waypoint de départ
   connu, /initialpose depuis RViz, ou les deux).
4. Tests rouges : waypoints contre la nouvelle carte ; refus de la bascule sans carte
   sauvegardée ; navigate_to vers un nom hors catalogue refusé ; bascule aller-retour
   en domaine 99 (simulation si disponible).

ESSAI PHYSIQUE (accord opérateur, bras en pose de repos)
- Bascule en navigation, pose initiale, puis ouest -> centre -> est -> ouest, deux tours.
  Mesurer l'écart de position et d'orientation à l'arrivée.
- Obstacle posé sur le trajet : replanification ou arrêt, jamais contact.
- Annulation d'un navigate_to depuis Hermes : arrêt.
- Retour en SLAM : la carte rechargée est celle de P15, rien n'est perdu.
Consigner dans tests/hardware/HW-EXEC-00x.md.

ACCEPTATION
3 waypoints atteints dans la tolérance de Nav2 sur 2 tours ; capabilities liste les 3 ;
bascules réversibles ; cadences de référence tenues pendant la navigation.
```

## P21 — Caméra couleur : un seul éditeur

Court, mais il conditionne la détection : deux processus qui publient le même flux depuis le même périphérique UVC donnent des images entrelacées et des `camera_info` contradictoires. La décision du bon éditeur est déjà cadrée par `docs/architecture/decisions/ADR-001-profondeur-astra.md`.

```text
P21 — /camera/color : un seul éditeur, défini par une unité

CONSTAT (bilan 2026-12-08)
- Deux éditeurs sur /camera/color/image_raw et /camera/color/camera_info : un
  v4l2_camera lancé à la main le 24/11 01:35 et le nœud astra_camera lancé le
  24/11 09:48, sur le même device UVC (Orbbec 2bc5:050f).
- orbbec-camera.service active ; un ros2 launch astra_camera astro_pro_plus.launch.xml
  tourne avec ppid 1 : vérifier s'il appartient à l'unité.

TRAVAIL
1. Identifier, pour chaque éditeur, le processus, son parent et son unité éventuelle.
2. Relire ADR-001 et décider quel éditeur est la référence (décision écrite ; si elle
   contredit l'ADR, amender l'ADR).
3. Exigences PERC/OPS : exactement 1 éditeur sur chaque topic caméra ; contrôle ajouté à
   smoke_check.sh et au moniteur de santé (défaut si > 1 éditeur).
4. Test rouge du contrôle (deux éditeurs en domaine 99 => défaut), puis correction.
5. OPÉRATEUR : accord pour arrêter le processus manuel.

VALIDATION
1 éditeur par topic ; couleur et profondeur à 30 Hz ; frame_id de camera_info cohérent
 avec la TF ; une image enregistrée et regardée ; même état après redémarrage de
 orbbec-camera.service.
```

## P22 — Détection d'objets et caméra du poignet

Prépare `search_object`, `follow_human` et plus tard `grasp_object`. Le point de vigilance est la charge du Jetson : la détection ne doit pas faire tomber les cadences du socle roulant.

```text
P22 — YOLO en service et qualifié ; caméra poignet SLOW traitée

CONSTAT (bilan 2026-12-08)
- /detections et /perception/detections : 0 éditeur. clawbot-yolo.service linked,
  enabled, inactive. Le dépôt contient aussi yolo-detector.service et
  yolo-inference.service (historiques).
- Caméra poignet : /wrist_camera/image_raw à 4,2-5 Hz, état DEGRADED, seul défaut de
  RobotHealth. Charge système 4,6, CPU 54 °C.
- Prérequis : P21 (un seul flux couleur).

TRAVAIL
1. Une seule unité de détection (clawbot-yolo) ; retirer ou archiver les autres, avec
   leurs liens dans /etc/systemd/system. Un seul nom de topic ; aligner les consommateurs
   (directeur, sentinel, MCP) et les exigences PERC existantes.
2. Détection démarrée par le gestionnaire de capacités (capacité perception), pas au boot
   sauf décision écrite.
3. Qualifier : cadence, latence image -> détection, format du message. OPÉRATEUR : poser
   3 à 5 objets courants dans la pièce ; relever détections correctes, manquées,
   fausses, à 1 et 2 m.
4. Mesurer la charge avec tegrastats : YOLO actif, /scan, /odom et /cmd_vel_safe doivent
   garder leurs cadences de référence. Sinon : réduire (résolution, fréquence, modèle
   TensorRT, cf. deploy/patches/) avant de livrer.
5. Poignet : chercher la cause des 4-5 Hz (format MJPEG/YUYV, résolution, exposition
   automatique en faible lumière, hub USB 2.0 partagé avec l'Orbbec). Soit corriger pour
   tenir le seuil, soit modifier l'exigence de seuil avec sa justification, de façon
   explicite. Ne pas baisser le seuil en silence.

ACCEPTATION
1 éditeur sur le topic de détection quand la capacité est active, 0 sinon ; tableau de
qualification dans le rapport ; cadences du socle tenues avec YOLO actif ; poignet OK
ou seuil révisé et approuvé.
```

## P23 — Cohérence des skills entre MCP et directeur

Deux raisons « indisponible » sont périmées et une liste blanche MCP autorise un skill que le directeur ne sait pas exécuter. Hermes prend ses décisions sur ces réponses : une raison fausse l'oriente mal quand il analyse un échec.

```text
P23 — Une seule liste de skills, des raisons « indisponible » vraies

CONSTAT (bilan 2026-12-08 et dépôt)
- clawbot_director/clawbot_director/skills.py, REGISTRE :
  express_state -> « LED et buzzer non cables (lot 7) » alors que /RGBLight et /Buzzer
  ont un abonné ; set_watch_mode -> « sentinel absent (lot 4) » alors que sentinel tourne
  (état IDLE, depth_available true).
- bridge_mcp/limits.py autorise grasp_object. Le bilan le dit absent du registre de
  production, le dépôt (main) le déclare indisponible : vérifier sur le tag de production.
- follow_human, search_object, look_at_board : « indisponible », raisons à revérifier.
- Nom de la primitive de déplacement : décidé en P19 (move_relative/rotate) ou à décider.

TRAVAIL
1. Exigences MCP/EXEC : une source unique des noms de skills (module partagé, par ex.
   clawbot_common) ; test : liste blanche MCP ⊆ registre du directeur, et inversement
   pour les skills exposés ; chaque raison « indisponible » correspond à une condition
   vérifiable (test qui échoue si la condition n'est plus vraie).
2. express_state : implémenter (LED + buzzer, aucun mouvement) si les topics répondent ;
   états à exprimer proposés par toi, courts.
3. set_watch_mode : implémenter en s'appuyant sur sentinel (interface existante).
4. Mettre à jour les raisons restantes avec leur vraie dépendance (ex. grasp_object :
   « détection P22 + bras P18 + planification de saisie non faite »).
5. Mettre à jour capabilities et la documentation des outils MCP.

VALIDATION PHYSIQUE (aucun mouvement)
express_state : couleur LED vue et buzzer entendu pour chaque état. set_watch_mode :
changement d'état de sentinel visible sur son topic. Appel de grasp_object depuis
Hermes : refus propre avec la bonne raison, aucun « skill inconnu ».
```

## P24 — Exploitation, redémarrage complet, nouveau bilan

Le robot n'a pas redémarré depuis le 23/11 et plusieurs fonctions ne tenaient qu'à des processus lancés à la main. Le redémarrage complet est la preuve finale que P15 à P23 tiennent sans intervention.

```text
P24 — Nettoyage, docs sur le réseau, test de redémarrage, bilan comparé

CONSTAT (bilan 2026-12-08)
- 135 fichiers fastrtps dans /dev/shm (17 Mo), beaucoup du 23-24/11 : processus morts
  sans nettoyage ; probable origine des endpoints fantômes (/execute_trajectory x2).
- Documentation MkDocs accessible seulement sur 127.0.0.1:8080.
- WORK_STATE.md daté du 2026-03-02, docs/ETAT-PROJET.md à vérifier.
- Réserves de mesure à reconfirmer au repos : EKF « Failed to meet update rate »
  (0,109 s) une fois, un callback de l'arbitre à 411,8 ms, SLAM « Message Filter dropping
  ... queue is full » deux fois.
- Uptime : 2 semaines 21 h ; clawbot-health.service (Telegram) inactive.

TRAVAIL
1. /dev/shm : supprimer seulement les fichiers sans processus vivant (fuser/lsof) ;
   exigence OPS + mécanisme pérenne (systemd-tmpfiles ou nettoyage au démarrage).
   Jamais un fichier en cours d'usage.
2. Docs : accès depuis le réseau local (bind ou proxy), réseau local seulement ;
   vérifier depuis une autre machine.
3. Réserves : 10 min robot au repos sans instrument, puis avec la mesure ; consigner
   les journaux EKF, arbitre, SLAM. Un défaut confirmé devient une exigence, sinon il
   est classé.
4. clawbot-health.service : décider (réparer, remplacer par l'alerte du moniteur de
   santé, ou retirer) et l'écrire.
5. OPÉRATEUR : accord pour un reboot complet. Après reboot, sans aucune commande
   manuelle : smoke_check.sh à 0 ; unités attendues actives ; carte P15 rechargée ;
   bras non démarré (à la demande) ; manette reconnectée ; 1 éditeur caméra ; diagnostics
   MCP corrects ; aucun endpoint en double ; temps jusqu'à « prêt » mesuré.
6. Mettre à jour WORK_STATE.md et docs/ETAT-PROJET.md.
7. Refaire le bilan lecture seule avec le même script et livrer un tableau
   « 2026-12-08 / après P24 » pour chaque constat du bilan initial.

ACCEPTATION
Reboot propre sans intervention ; nouveau bilan où les sections « dégradé » et « ne
marche pas » ne contiennent plus que des points connus et datés.
```
