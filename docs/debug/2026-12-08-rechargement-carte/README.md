# Rechargement de la carte SLAM : la grille change au démarrage

Dossier de problème du 2026-12-08. Il documente un échec reproductible, les mesures qui
l'encadrent, les hypothèses encore ouvertes et les tests qui permettent de les trancher.
Aucune solution n'est appliquée ici : P15 est suspendu et la production est revenue sur
`prod-20261123-c05a-rel`.

## 1. Résumé pour décideur

- La carte courante a été sauvegardée à chaud et vérifiée : `.pgm/.yaml` identiques à la
  grille en mémoire, zéro cellule d'écart.
- Le `.posegraph` se recharge ; slam_toolbox journalise bien
  `Load From File .../maison_20261208.posegraph`.
- Mais sur le robot, la grille rendue après redémarrage est **169 x 187** au lieu de
  **169 x 87**, et `map -> base_link` passe de **55,9°** à **35,7°**.
- En domaine 99, sans scans, la même configuration rend exactement 169 x 87. C'est
  l'arrivée des scans réels qui fait diverger le repère.
- Indice principal : `map_start_pose` est injecté dans le code comme **pose odométrique**
  du premier scan (`SetOdometricPose`), pas comme pose corrigée dans `map`. La valeur
  enregistrée était la pose dans `map` ; la pose odométrique au moment de la sauvegarde
  était `[0.020, -0.025, 1.066]`. Ce couple n'a pas encore été testé.

## 2. État actuel (2026-12-08 21:12)

| Élément | Valeur |
|---|---|
| Production | `/home/jetson/clawbot`, `prod-20261123-c05a-rel`, `94eea8f` |
| SLAM | actif, reparti sur une grille fraîche après retour arrière |
| Télépération | active (manette appairée mais déconnectée, `/dev/input/js0` absent) |
| P15 | code sur `main` (tag `rel-P15` = `eeb8de0`), **non déployé** |
| Carte de référence | `maps/maison_20261208.{pgm,yaml,posegraph,data}` sur `main` |
| Sauvegarde de déploiement | `~/clawbot_backups/20261208-204002` (149 Mo) |
| Tag de production P15 | supprimé : ne correspondait plus à ce qui tournait |

Conséquence : la carte de référence est conservée, mais SLAM ne la recharge pas. Toute
personne qui repart de `main` doit savoir que le rechargement automatique y est encore
actif et non validé.

## 3. Faits mesurés

### 3.1 La sauvegarde est fidèle

Sauvegarde à chaud le 2026-12-08 à 19:13, sans arrêter SLAM :

| Métrique | Grille en mémoire | Fichier `.pgm` | Écart |
|---|---|---|---|
| dimensions | 169 x 87 | 169 x 87 | 0 |
| origine | -1,225626 ; -2,335623 | -1,23 ; -2,34 (arrondi YAML) | < 0,01 m |
| connues | 5 705 | 5 705 | 0 |
| libres | 5 223 | 5 223 | 0 |
| occupées | 482 | 482 | 0 |
| isolées | 19 | 19 | 0 |

Fichiers : `maison_20261208.pgm` (14 717 o, md5 `5b19255c83e4821108ae783341967b11`),
`.yaml` (133 o, `07edaac008eacf1a9b63233d2edb8a8b`), `.posegraph` (3 812 303 o,
`097c40892046648e0006633d7416a40e`), `.data` (142 201 o,
`529592b75ba4394a1740906e3a1a9cac`).

### 3.2 Le rechargement statique est exact

En domaine 99, sans scans, avec le même `.posegraph` :

| Configuration | Grille rendue | Connues | Occupées | Isolées |
|---|---|---|---|---|
| `mode=mapping`, `map_start_pose=[0,0,0]` | 169 x 87 | 5 705 | 482 | 19 |
| `mode=mapping`, `map_start_pose=[0.035,0.036,-0.09]` | 169 x 87 | 5 705 | 482 | 19 |
| `mode=localization`, `map_start_pose=[0.055,0.011,0.976]` | 169 x 87 | 5 705 | 482 | 19 |

Journal du chargement : `Load From File /home/jetson/clawbot/maps/maison_20261208.posegraph`,
puis `Mapper <- m_pGraph`. Un premier essai sans `map_start_pose` ni `map_start_at_dock`
échoue avec : `LocalizationSlamToolbox: Map starting pose not specified`.

Conclusion partielle : le fichier sérialisé contient bien la carte attendue. Le problème
n'est pas le contenu du graphe, il apparaît quand des scans réels sont traités.

### 3.3 Le rechargement sur le robot diverge

Trois redémarrages réels, robot immobile :

| Essai | Mode | `map_start_pose` | Grille après 12-15 s | `map -> base_link` |
|---|---|---|---|---|
| 1 | mapping | `[0.055, 0.011, 0.976]` | 169 x 187, 8 431 connues, 7 770 libres, 661 occupées, 28 isolées | `[-0.122, 0.268, 0.614]`, 35,2° |
| 2 | mapping | `[0.023, 0.008, -0.090]` | 179 x 105, 6 785 connues, 6 113 libres, 672 occupées, 18 isolées | non relevé proprement |
| 3 | localization | `[0.055, 0.011, 0.976]` | 169 x 187, 8 382 connues, 655 occupées, 26 isolées, stable sur 8 s | `[-0.122, 0.268, 0.623]`, 35,7° |

Référence avant redémarrage : `map -> base_link = [0.055, 0.011, 0.976]` (55,9°),
`odom -> base_link = [0.020, -0.025, 1.066]` (61,1°), donc
`map -> odom = [0.023, 0.008, -0.090]` (-5,2°, cohérent avec la correction SLAM de +5,4°
du dossier du 24/11).

Comparaison de l'essai 2 avec la carte sauvegardée, à origine identique :
94,0 % des cellules occupées sauvegardées sont encore occupées, mais la précision dans la
fenêtre n'est que de 71,6 % (453 cellules communes sur 633), avec 39 cellules occupées
hors fenêtre. Ce n'est pas une carte perdue, c'est une carte déformée/étendue.

### 3.4 Ce qui a été éliminé

- Le `.posegraph` n'est pas vide ou corrompu : il rend 169 x 87 sans scans.
- Le fichier `.pgm/.yaml` est fidèle : identité parfaite avec la grille vive au moment de
  la sauvegarde.
- Le mode `localization` seul ne suffit pas : il rend 169 x 187 sur le robot, alors qu'il
  rend 169 x 87 en domaine 99.
- La carte ne continue pas de grandir indéfiniment : les deux mesures de l'essai 3, à 8 s
  d'intervalle, sont identiques (8 382 connues, 655 occupées). La déformation se produit
  au premier scan, puis se fige.

## 4. Reproduction minimale

### 4.1 Sans robot (domaine 99)

```bash
cd /home/jetson/clawbot
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=99
ros2 run slam_toolbox async_slam_toolbox_node --ros-args \
  -p base_frame:=base_link -p odom_frame:=odom -p map_frame:=map \
  -p scan_topic:=/scan -p mode:=mapping -p use_sim_time:=false \
  -p map_file_name:=/home/jetson/clawbot/maps/maison_20261208 \
  -p map_start_pose:="[0.055, 0.011, 0.976]"
```

Dans une autre console, mesurer :

```bash
ROS_DOMAIN_ID=99 /usr/bin/python3 \
  ~/.hermes/skills/clawbot/clawbot-ros2-diagnostics/scripts/analyse_carte_live.py 10
```

Sans scans, la grille reste 169 x 87. Ce montage ne reproduit donc pas la divergence ; il
sert seulement à prouver que le graphe chargé est bon.

### 4.2 Avec le robot (domaine 28, accord opérateur requis)

La reproduction utile demande un redémarrage de `clawbot-slam` avec le `.posegraph` et un
`map_start_pose`, puis une mesure de `/map` et de TF pendant que le lidar publie. C'est ce
qui a été fait le 2026-12-08 ; chaque essai est dans le journal de déploiement
`deploy/journal/2026-12-08_p15_deploiement.md`.

## 5. Ce que dit le code de slam_toolbox (Humble)

Source : `SteveMacenski/slam_toolbox`, branche `humble`,
`src/slam_toolbox_common.cpp`.

### 5.1 Lecture des paramètres

- `map_start_pose` (double[3]) fait choisir `START_AT_GIVEN_POSE`.
- `map_start_at_dock` fait choisir `START_AT_FIRST_NODE` quand il vaut `true`. Le code
  teste d'abord `map_start_pose` ; les deux paramètres ensemble donnent donc la priorité à
  `map_start_pose`. Piège : `map_start_at_dock: false` ne désactive pas le chargement ; le
  paramètre est présent, donc le code choisit `START_AT_GIVEN_POSE` avec la pose par défaut
  (0, 0, 0).
- Sans l'un des deux, le chargement est refusé avec le message déjà observé.

### 5.2 Utilisation de la pose initiale

Dans `deserializePoseGraphCallback`, `START_AT_GIVEN_POSE` :

```cpp
processor_type_ = PROCESS_NEAR_REGION;
process_near_pose_ = std::make_unique<Pose2>(initial_pose.x, initial_pose.y,
                                             initial_pose.theta);
```

Puis, dans `addScan` / `PROCESS_NEAR_REGION` :

```cpp
range_scan->SetOdometricPose(*process_near_pose_);
range_scan->SetCorrectedPose(range_scan->GetOdometricPose());
processed = smapper_->getMapper()->ProcessAgainstNodesNearBy(range_scan, false, &covariance);
update_reprocessing_transform = true;
```

La valeur de `map_start_pose` est donc utilisée comme **pose odométrique** du premier scan,
pas comme pose corrigée dans `map`. C'est le point central : le nom du paramètre suggère
une pose dans `map`, le code l'injecte dans le repère odométrique.

### 5.3 Effet sur les scans suivants

`setTransformFromPoses` calcule `map -> odom` à partir de la pose corrigée et de la pose
odométrique, puis, si `update_reprocessing_transform` est vrai, calcule
`reprocessing_transform_` entre la pose odométrique sérialisée et la pose odométrique
courante. Si la pose fournie est une pose `map` et non une pose `odom`, la correction
`map -> odom` est injectée une seconde fois : c'est cohérent avec les 20° d'écart et la
grille 169 x 187 observés.

## 6. Hypothèses classées

### H1 (principale) — la pose initiale doit être la pose odométrique de sauvegarde

La valeur enregistrée dans `config/carte_reference.yaml` est la pose du robot dans `map` :
`[0.055, 0.011, 0.976]`. La pose odométrique mesurée après le redémarrage, EKF non
redémarré, est `[0.020, -0.025, 1.066]` (la valeur exacte à 19:13 reste à confirmer : elle
a dérivé de 1,7° entre 20:41 et 20:46). Si `map_start_pose` est consommé par
`SetOdometricPose`, c'est cette seconde valeur qu'il faut fournir.

Test discriminant : redémarrer SLAM avec `mode=mapping` et
`map_start_pose: [0.020, -0.025, 1.066]`, robot immobile, puis mesurer `/map` et
`map -> base_link`. Attendu si H1 est vraie : 169 x 87 et `map -> base_link` proche de
`[0.055, 0.011, 0.976]` à quelques degrés près.

Pourquoi les essais précédents ne l'ont pas testée : les valeurs essayées étaient
`[0.055, 0.011, 0.976]` (pose map), `[0.023, 0.008, -0.090]` (map -> odom), `[0,0,0]` et
`[0.035, 0.036, -0.09]` (variantes de la correction), jamais la pose odométrique.

### H2 — le premier scan réel diffère trop des scans sauvegardés

Le robot peut avoir changé d'apparence (bras, pince, caméra) ou l'environnement peut avoir
bougé ; le matcher, mal initialisé, s'accroche à un mur symétrique du couloir.

Test discriminant : comparer le premier scan reçu après redémarrage au dernier scan du
graphe ; ou redémarrer avec le robot dans une zone non symétrique ; ou publier un scan
enregistré à la place du scan réel. Si le résultat redevient 169 x 87, H2 est en cause.

### H3 — le TF du premier scan est périmé (file d'attente pleine)

Les journaux des redémarrages contiennent `Message Filter dropping message: frame
'laser_link' ... queue is full`. Si le premier scan est traité avec une transformation
périmée, il peut être placé au mauvais endroit.

Test discriminant : augmenter `transform_timeout` et `scan_queue_size`, ou mettre SLAM en
pause (`/slam_toolbox/pause_new_measurements`) jusqu'à ce que TF soit stable, puis
relâcher. Si la grille reste 169 x 87, H3 est en cause.

### H4 — le mode localization ajoute quand même un nœud

`LocalizationSlamToolbox` peut ajouter le scan courant comme nœud de localisation, ce qui
suffit à étendre la grille si la pose est fausse. L'essai 3 montre que la grille se fige
après le premier scan, ce qui est compatible.

Test discriminant : charger en localization avec les mesures en pause avant tout scan,
mesurer, puis reprendre les mesures et mesurer à nouveau. Si la grille reste 169 x 87 en
pause et grandit à la reprise, H4 est confirmée.

### H5 — le graphe contient plus de nœuds que la grille vive

Éliminée : en domaine 99 sans scans, le même `.posegraph` rend 169 x 87, 5 705 connues,
482 occupées, 19 isolées. Le graphe ne contient pas d'historique caché qui expliquerait
l'élargissement.

### H6 — le repère `map` du graphe n'est pas celui de la carte sauvegardée

Possible mais moins probable : la carte `.pgm` a été produite par la grille vive, et le
graphe rend cette même grille sans scans. Si H1 est fausse, il faudra comparer la pose du
dernier nœud du graphe à la pose `/pose` publiée au moment de la sauvegarde.

## 7. Tests discriminants (ordre proposé)

1. **H1 d'abord**, car elle est la plus probable et la moins coûteuse : un seul paramètre
   change, aucun code. Redémarrer avec la pose odométrique `[0.020, -0.025, 1.066]`.
2. **H3** si H1 échoue : mettre les mesures en pause au démarrage, attendre TF, mesurer,
   puis relâcher.
3. **H4** : même essai en localization avec pause initiale.
4. **H2** : si les trois précédents échouent, comparer les scans et tester un scan
   enregistré.
5. **H6** : inspecter la pose du dernier nœud du graphe (sérialisation) et la comparer à
   `/pose` au moment de la sauvegarde.

Chaque test doit être fait robot immobile, avec la même carte et la même pose physique,
et documenté avec : grille (dimensions, connues, occupées, isolées), `map -> base_link`,
`map -> odom`, et le journal des 30 premières secondes.

## 8. Critères d'acceptation d'une solution

Une solution n'est retenue que si, robot immobile, après redémarrage de `clawbot-slam` :

- `/map` fait 169 x 87 ± 1 cellule, avec 5 705 connues ± 1, 482 occupées ± 1, 19 isolées ± 1 ;
- `map -> base_link` reste à moins de 5 cm et 2° de `[0.055, 0.011, 0.976]` ;
- la chaîne `map -> odom -> base_footprint -> base_link -> laser_link` est complète ;
- la grille est stable sur 60 s ;
- `smoke_check.sh` reste conforme ;
- un petit déplacement manuel aller-retour ne crée ni mur double ni saut de `map -> odom`.

Si ces critères ne sont pas tenus, la carte `.pgm/.yaml` reste la référence pour Nav2 et
le rechargement automatique par SLAM n'est pas activé.

## 9. Pistes de solution (à arbitrer, non appliquées)

- **A. Pose odométrique** : stocker dans la configuration la pose `odom` de sauvegarde
  (`[0.020, -0.025, 1.066]`) et la passer à `map_start_pose`. C'est la piste H1.
- **B. Démarrage au premier nœud** : utiliser `map_start_at_dock: true`, qui choisit
  `START_AT_FIRST_NODE` et ne demande aucune pose. À tester seulement si le premier nœud
  du graphe correspond à la position physique actuelle, ce qui n'est pas le cas a priori.
- **C. Chargement en pause** : charger le graphe, garder les mesures en pause, stabiliser
  TF, puis reprendre. Utile si H3/H4 est la cause.
- **D. Carte statique + AMCL** : ne pas recharger le graphe dans SLAM ; servir la carte
  `.pgm/.yaml` à Nav2/AMCL en P20. C'est la voie la plus simple si la cartographie en
  ligne n'est plus nécessaire.
- **E. Carte statique + localization** : charger le graphe dans un nœud de localisation
  dédié, avec les mesures en pause, et garder `/map` figé. À réserver si la localisation
  SLAM est préférée à AMCL.

## 10. Artefacts

Depuis P15b, le graphe et les métadonnées sont rangés hors dépôt, sous
`/var/lib/clawbot/maps/maison_20261208/` (`map.posegraph`, `map.data`, `map.pgm`,
`map.yaml`, `meta.json`). Le dépôt ne garde que `maps/maison_20261208.pgm/.yaml`.

Dossier externe : `~/debug-artifacts/2026-12-08-rechargement-carte/`.

| Fichier | Contenu |
|---|---|
| `maison_20261208.pgm/.yaml` | carte de référence sauvegardée |
| `carte_apres_p15.pgm/.yaml` | grille après le rechargement divergent |
| `carte_live2.txt/.png` | métriques de la carte vive avant sauvegarde |
| `p15_loc1.png`, `p15_loc2.png` | rendus de l'essai localization, à 8 s d'intervalle |
| `p15_carte_final.png`, `p15_carte_final2.png` | rendus de l'essai mapping corrigé |
| `p15_slam_reload_99.log` | échec « Map starting pose not specified » |
| `p15_slam_reload_99b.log` | chargement réussi en domaine 99 |
| `p15_sauvegarde.log` | sortie de `serialize_map` et `map_saver_cli` |
| `p15_smoke_avant/apres/rollback.log` | contrôles de fumée avant, après et après retour arrière |
| `p15_check_unit.log` | check unitaire complet avec télépération arrêtée |
| `MANIFEST.sha256` | empreintes des artefacts |
| `etat.txt` | date, tag de production, unités actives au moment de la fiche |

Journaux versionnés : `deploy/journal/2026-12-08_p15_rapport.md` et
`deploy/journal/2026-12-08_p15_deploiement.md`.

## 11. Questions ouvertes

1. La pose odométrique `[0.020, -0.025, 1.066]` est-elle bien celle du dernier nœud du
   graphe au moment de la sauvegarde ? À vérifier en lisant le `.posegraph` ou en
   comparant `/pose` et TF au moment d'une nouvelle sauvegarde.
2. Le premier scan après redémarrage est-il identique à ceux du graphe ? Le bras était en
   pose `[90, 180, 0, 9, 42, 145]`, hors de la pose de repos validée ; il faut vérifier
   qu'il n'introduit pas de points nouveaux.
3. Le `Message Filter dropping ... queue is full` est-il concomitant du premier scan
   traité, ou seulement du bruit de démarrage ?
4. La carte doit-elle rester modifiable après rechargement (mapping) ou seulement
   localisable (localization/AMCL) ? La réponse change la solution.
5. Faut-il conserver le `.posegraph` dans git (3,8 Mo) ou seulement le `.pgm/.yaml` et
   régénérer le graphe à la demande ?
