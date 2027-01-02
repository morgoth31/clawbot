# Plan de développement — Clawbot X3 Plus

Ce fichier est **le seul plan**. `CLAWBOT_SPEC_V3.md` garde le but, l'architecture et ce qui
disparaît ; son §10 renvoie ici. Le plan de cartographie et de préhension fourni par
l'opérateur est versé **tel quel** dans
[`plans/2027-01-01-cartographie-prehension.md`](plans/2027-01-01-cartographie-prehension.md) ;
il est intégré aux étapes 3, 4 et 5, et ses écarts avec les mesures de ce dépôt sont signalés,
pas effacés.

Version : 2027-01-01, depuis `9f6bc79` (`feat/carto-prehension`).

## Prochaine tâche — une seule

**B-4 — Rejouer base, rotation et bras sur la frontière matérielle commune, sans régression.**

Le contrat est écrit (`docs/architecture/frontiere-materielle.md`) et ses règles statiques sont
tenues par `tests/test_contrat_materiel.py` : les deux sorties n'ont qu'un éditeur autorisé, la
chaîne du bras passe par `arm_guard` dans tous les modes, et `tf_odom` ne peut plus doubler
l'EKF. Ce qui manque n'est pas le code, c'est **la preuve que rien n'a régressé** en le
branchant : base, rotation et geste du bras doivent repasser les mêmes tolérances qu'avant.

| | |
|---|---|
| Statut | en cours : il ne reste que le **geste du bras** |
| Dépend de | P2-01 (fusionnée dans `feat/carto-prehension`, `eaf9424`) |
| Acteur | Hermes |
| Acquis | désarmé immobile, base, rotation, refus en mouvement, base bloquée pendant la réservation : 5/5 ; arrêt en 0,31 s à la mort du nœud d'état : 5/5 |
| Critère restant | 5 essais : chaque axe à 3° au plus de l'angle **demandé**, puis retour au transport à 3° au plus |
| Preuve | `docs/preuves/2027-01-02-frontiere/` ; banc séparé : 25 gestes sur 25 après correctif |

## L'ordre du plan

Le plan suit désormais cinq étapes, et une seule est ouverte à la fois :

1. **P2-01 — État et permis de sûreté uniques.** Codé, testé, poussé sur
   `feat/safety-state-p2-01` ; en attente de relecture du diff par l'opérateur.
2. **Frontière matérielle commune (B).** Contrat unique entre simulation, HIL et robot.
   C'est l'étape ouverte.
3. **HIL minimal (C).** Conteneur sur le Jetson, câble Ethernet, S1 et bras côté robot,
   Gazebo côté station. Inventaire fait (`docs/hil/conteneur-hil.md`), conteneur défini,
   **non lancé**.
4. **Mission en simulation (D).** Appartement, exploration, balle orange, saisie, dépôt.
5. **Après HIL — calibrations.** Tout ce qui exige la main sur le robot : hauteur sous
   `base_link`, damier des deux caméras, recalage profondeur, netteté du poignet, zéros des
   servos 3 et 4. Rien de tout cela ne bloque la simulation ni le HIL, et rien n'en est
   fait aujourd'hui.

### Évolutions ajoutées le 2027-01-01

Elles ne passent pas devant le chemin principal (frontière, HIL, mission simulée).

| Ordre | Tâche | Quand |
|---|---|---|
| 1 | P6-03, lecture des enregistrements par Hermes | dès maintenant : outillage, aucun mouvement |
| 2 | P3-06, MPPI | après la frontière commune ; le test de sens prend cinq minutes |
| 3 | P7-01 à P7-04, conversation au clavier puis « stop » local | après P2-01, en simulation |
| 4 | P5-07, détection par description | après P5-03 |
| 5 | P3-07, exploration guidée par le sens | après l'appartement simulé et P5-07 |
| 6 | P7-05 et P7-06, voix complète | après P7-04 |

## Comment lire ce plan

Une étape à la fois ; une tâche à la fois. Une étape est finie quand la démonstration de fin
fonctionne, pas quand un document est écrit.

**Statuts autorisés** : `à faire`, `en cours`, `bloqué`, `fait en simulation`, `fait sur robot`.

`fait en simulation` signifie : terminé et **prouvé hors du robot** (sandbox, SIL, banc
factice, ou relevé en lecture seule). Un résultat de simulation ne vaut jamais pour le robot.
`bloqué` signifie : une dépendance extérieure manque (décision de l'opérateur, mesure
physique, jeton). Tout `fait` porte une preuve liée.

**Types de preuve**, cités dans la colonne *Preuve* :

- `[P]` fichier versé dans `docs/preuves/` — le plus fort, rejouable ;
- `[J]` entrée datée de `JOURNAL.md` + commit, sans fichier de mesure conservé ;
- `[B]` banc séparé de l'opérateur, rapport daté, **non rejoué dans ce dépôt** ;
- `[M]` mesure faite le 2027-01-01 et recopiée dans `docs/preuves/2027-01-01-sil/robot/`.

---

## Étape 0 — Dégeler et stabiliser le dépôt

Démonstration de fin : un clone neuf compile, les tests sortent à 0, et `clawbot sim` permet
un déplacement virtuel mesuré suivi d'un arrêt.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P0-01 | Prouver qu'un clone neuf de `feat/carto-prehension` compile et teste à zéro | à faire | — | clone neuf, `./clawbot test` sort **0** avec 0 échec | à verser dans `docs/preuves/` | — | Hermes |
| P0-02 | Comparer la copie de `s1_reflexes/` du Jetson au dépôt publié, en lecture seule | fait | P0-01 | listes de sommes de contrôle des deux côtés, écarts nommés fichier par fichier : **19 fichiers de chaque côté, 18 identiques, 1 écart** — `src/reflex_translation_node.cpp`, où le Jetson n'a pas la trace de démarrage de `8d50b83` (24 lignes) | `[M]` 2027-01-01 : `sha256sum` des deux arbres, écart de 24 lignes ; sauvegarde `/home/jetson/sauve-20270101-1927` | `9f6bc79` | Hermes + opérateur |
| P0-03 | `clawbot sim` démarre et se déplace | fait en simulation | — | 30 démarrages verts, puis déplacement mesuré | `[P]` `demarrages/verdicts.json` (30/30), `[P]` `series/ref-01` | `17b9a9f`, `1fb226a` | Hermes |
| P0-04 | Commande unique `clawbot` avec `sim` et `test` | fait en simulation | — | `./clawbot test` exécute 851 tests, 0 échec | `[M]` log de banc `.carto/tests-apres3.log` : 851 tests, 0 échec, 17 ignorés (833 avant la branche) | `11afc64` | Hermes |
| P0-05 | Archiver les branches hors périmètre | en cours | — | toutes les branches locales du serveur et du Jetson sous `archive-v2`, plus aucune branche orpheline | `git ls-remote` : tag `archive-v2/jetson/main` présent ; branches `archive` présente | `588acb6` | Hermes |

## Étape 1 — Réflexes (système 1)

Démonstration de fin : le robot simulé s'arrête devant un mur, puis recule seul.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P1-01 | L'arrêt d'urgence coupe la base | fait en simulation | — | `/cmd_vel_safe` à zéro en moins de 60 ms, maintenu jusqu'au relâchement | `[J]` + `s1_reflexes/src/reflex_translation_node.cpp:74` (abonnement `/safety/estop`) | `8d50b83` | Hermes |
| P1-02 | Le gabarit décrit le vrai robot | fait en simulation | — | 0 contact sur les 9 trajectoires de `test_enveloppe.cpp` | `[J]` + `s1_reflexes/test/test_enveloppe.cpp` ; gabarit 0,307 × 0,247 m dans `config/reflexe_reel.yaml` | `8d50b83` | Hermes |
| P1-03 | Rotation par goal **avec S1**, après le correctif du châssis | fait en simulation | P0-03 | 3 essais à +1,57 rad et 3 à −1,57 rad dans ±3°, aucun `invalid_input` d'inclinaison : **6/6, écart −1,14° au plus, zéro refus, inclinaison 0,45° max** | `[P]` `preuves/2027-01-01-rotation/` (`rotG-02`, `rotD-02`) | `9f6bc79` | Hermes |
| P1-04 | `rear_m` : la mesure arrière vaut 0,0 m en toutes circonstances | à faire | P1-03 | `rear_m` > 2 m quand 2,8 m sont libres derrière ; aucun cycle à 0,0 | `[P]` `series/dir-tourneG-01/essai-01.json` (`rear_m: 0.0`) | — | Hermes |
| P1-05 | Le service `clawbot-reflexes` du dépôt est bien celui qui tourne sur le robot | à faire | P0-02 | le binaire lancé par l'unité est construit depuis `s1_reflexes/` versionné, commit affiché au démarrage (`reflex_translation_node.cpp:176`) | `[M]` 2027-01-01 : fichiers à `9f6bc79`, binaire compilé et installé à 19:31 (`strings` y trouve « reflexe vivant »), `commit.env` = `9f6bc79` ; **le processus en cours est encore celui de `4bed855`**, le redémarrage reste à faire par l'opérateur | `9f6bc79` | Hermes + opérateur |
| P1-06 | Servo en échec jamais signalé (`-1` publié comme un angle valide) | à faire | — | un servo qui répond `-1` est publié `INVALID`, et un test le couvre | `clawbot_base_driver/clawbot_base_driver/base_driver.py:370` publie la valeur brute sans contrôle | — | Hermes |

## Étape 2 — Robot et HIL

Démonstration de fin : même trajet en `sim` et en `hil`, puis à la manette sur le robot, avec
les protections vérifiées et l'opérateur présent.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P2-01 | Un nœud unique publie l'armement, l'état et le permis de mouvement | **fait en simulation, en relecture** | P1-05 | `/safety/reflex_permit` a **1** éditeur et `/safety/hold` n'est vrai que sur arrêt d'urgence, `FAULT_LATCHED` ou mesure périmée ; le bras n'est autorisé que pendant une réservation, base mesurée immobile 0,5 s ; le nœud ne crée aucun éditeur `/cmd_vel_safe` | `[P]` `docs/preuves/p2-01/p2-01.diff` et **874 tests, 0 échec**, dont 17 contrats de sûreté et 6 sur la mort du nœud | `fc6f85f` sur `feat/safety-state-p2-01` | Hermes |
| P2-02 | Arbre du robot propre et sur une branche publiée | fait | — | Jetson sur une branche publiée, `git status` vide | `[M]` 2027-01-01 : `feat/carto-prehension` @ `9f6bc79`, arbre propre, sauvegarde `/home/jetson/sauve-20270101-1927` | `9f6bc79` | opérateur |
| P2-03 | Mode `hil` avec le Jetson dans la boucle | à faire | P2-01, P2-02 | le même scénario passe en `sim` et en `hil`, latence et cadences relevées | `[P]` `README.md` : `clawbot hil` est aujourd'hui un **factice local, sans Jetson** | — | Hermes |
| P2-04 | Renommer `clawbot hil` en `clawbot factice` | à faire | — | `clawbot hil` renvoie le même avertissement qu'aujourd'hui, `factice` est le nom documenté | `clawbot:596-598` (`hil` = ancien alias de `factice`) | — | Hermes |

## Étape 3 — Exploration 2D

Démonstration de fin : une pièce réelle cartographiée sans aide. En simulation, la cible est
une pièce de 6 × 6 m couverte avec S1 dans la boucle.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P3-01 | Rotation par goal fiable | fait en simulation | P1-03 | 5 essais `dyaw` 1,57 rad à ±5 %, sans `NO_PROGRESS` : couvert par **6 essais** (3 par sens) à **±1,9 %** au plus, sans `NO_PROGRESS` | `[P]` `preuves/2027-01-01-rotation/` ; `fix-tourne-01` reste **écarté** (essai invalide, matrice IMU inversée par ma faute) | `9f6bc79` | Hermes |
| P3-02 | Nav2 sort sur `/cmd_vel/nav`, SLAM et Nav2 ensemble, exploration sans AMCL | fait en simulation | — | SLAM + Nav2 + `explore_lite` coexistent sans double `map → odom` ; test d'invariant au vert | `[J]` 851 tests dont `tests/test_cartographie_prehension.py` | `d6334ac`, `57bfb8c` | Hermes |
| P3-03 | Exploration autonome **avec S1**, jeton posé par l'opérateur | **échec au critère** : 4 essais conformes sur 5 | P3-01 (P2-01 n'est **pas** requis en simulation : l'arbitre y publie déjà le permis) | 5 essais sur 5, ≥ 95 % de la surface libre couverte, 0 contact : **4/5**, couverture 96,9 à 97,7 %, **0 contact**, l'essai 5 n'est jamais parti (`rclpy` a tué deux nœuds Python au démarrage, défaut de banc) | `[P]` `preuves/2027-01-01-exploration/` — `bilan.json` et les cinq `mesure.json` | `40f7d9c` | Hermes (jeton : opérateur) |
| P3-04 | Skills `navigate_to`, `save_map`, `explore` | en cours : `navigate_to` écrit, à rejouer avec S1 ; `save_map` et `explore` à faire | P3-02 | `navigate_to` est un vrai client `NavigateToPose` annulable avec motif d'échec ; `explore` revient au départ seul | `[B]` 2027-01-02, Nav2 et Gazebo **sans S1** : 4 buts atteints sur 4, écart réel 11 à 13 cm ; annulation et arrêt d'urgence rendus en 0,11 s, base immobile ensuite ; but hors de la pièce refusé (`docs/preuves/2027-01-02-yoloe-navigation/`) ; `save_map` refuse encore | — | Hermes |
| P3-05 | Carte sauvegardée et rechargée sans dérive de pose initiale | à faire | P3-04 | pose initiale retrouvée à moins de 15 cm après rechargement | défaut documenté sur le robot (`4bed855`, message de commit) | — | Hermes |
| P3-06 | **MPPI omnidirectionnel** contre Regulated Pure Pursuit | en cours | P3-03 | test de sens réussi, puis 5 séries de `clawbot_sim/scripts/comparer_controleur.py` par contrôleur : 6 trajets sur 6, 0 contact ; adopté seulement si le trajet « gauche » est plus court en temps, avec moins de 15° de rotation. Le défaut reste `rpp` | `[B]` 2027-01-01, banc RoboStack : MPPI part **à l'opposé du but** sur tous les axes, quels que soient les critères ; cause non établie (paquet du banc suspecté). À rejouer avec les paquets apt de l'image. Lisseur et seuil latéral corrigés dans `config/nav2_mppi.yaml` | — | Hermes |
| P3-07 | **Exploration guidée par le sens** (type R2F) | à faire | P3-03, P3-04, P5-07 | 10 recherches d'objet dans l'appartement, mêmes départs : temps médian réduit d'au moins 25 % contre `explore_lite`, sans perdre de réussite. Étape intermédiaire sans modèle : rendre le poids de la distance réglable (`explore_lite` la multiplie par la résolution de la carte, donc par 0,05) | calcul du modèle sur la station ; repli sur `explore_lite` s'il ne répond plus | — | Hermes |

## Étape 4 — Carte 3D

Démonstration de fin : le nuage de la pièce, juste à 5 cm près.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P4-01 | Scan 3D sans TF concurrent | fait en simulation | — | `scan3d.launch.py` n'apparaît pas parmi les éditeurs de `/tf` ; test au vert | `[J]` + `tests/test_cartographie_prehension.py:64` | `488e365` | Hermes |
| P4-02 | Scan 3D pendant l'exploration, murs à moins de 3 cm | à faire | P3-03, P4-01 | 3 distances de murs vérifiées à ±3 cm sur le nuage exporté | `[B]` le plan rapporte 58 768 points, murs à 2 mm en médiane, sur un banc sans S1 | — | Hermes |
| P4-03 | Câbler `astra_portee_min` (1,15 m) dans `generer_modele.py` | à faire | — | le modèle généré déclare la portée minimale de l'Astra réel | `[B]` §6 du plan ; aujourd'hui la valeur n'est pas un argument du générateur | — | Hermes |
| P4-04 | Export `.ply` et contrôle du nuage | à faire | P4-02 | `rtabmap-export` produit un `.ply` lisible, distances vérifiées dessus | — | — | Hermes |

## Étape 5 — Saisie

Démonstration de fin : 8 saisies sur 10, de la recherche à la levée.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P5-01 | Pince : les six articulations suivent, à trois poses du bras | fait en simulation | — | 10 vérifications sur 10 : trois poses atteintes (écart 0,0 rad), ouverture et fermeture à chaque pose, six articulations en mouvement, écart 0,0 rad | `[P]` `docs/preuves/2027-01-01-carto/b9-pince.json` | `712d3ff` | Hermes |
| P5-02 | MoveIt planifie **et exécute** quatre buts articulaires | fait en simulation | P5-01 | 4 buts sur 4, code 1 (`SUCCESS`), écart max **0,00951 rad** < 0,02 | `[P]` `docs/preuves/2027-01-01-carto/b10-moveit.json` | `9f6bc79` | Hermes |
| P5-03 | YOLO + localisateur 3D sur balle de 4 cm | en cours : **20/20 au banc**, à rejouer dans l'image | P4-03 | erreur < 1,5 cm entre 1,2 et 1,8 m, 20 mesures, pose Gazebo comme référence | `[B]` 2027-01-02 avec YOLOE-26 : balle de 4 cm, médiane 7,0 mm, maximum 8,3 mm (`scenario_objets_3d.py`) ; `[B]` 6 mm rapportés sur une balle de 8 cm, non rejoué ici | `70aeda6` | Hermes |
| P5-04 | Saisie par `saisie.planifier()`, base déjà placée | en cours : **10/10 au banc**, à rejouer dans l'image | P5-02 | 9 essais sur 10, chaîne gardée, balle de 4 cm montée de plus de 3 cm et tenue 2 s ; 0 violation de tolérance de `bras_controller` | `[B]` 2027-01-02 : 10/10, montée de 53 à 62 mm, base glissée de 0,5 mm au plus, à travers `arm_guard` (`scenario_pince.py`, `scripts/frontiere/b9-b10.sh`) | — | Hermes |
| P5-05 | Saisie complète : recherche, approche, deux mesures, fermeture, levée | à faire | P5-04, P2-08 | 8 essais sur 10 | — (le plan ne rapporte aucune saisie complète : ses 4/5 et 3/3 sont la base déjà placée) | — | Hermes |
| P5-08 | **Détecter la prise** par l'arrêt de la pince avant sa consigne | à faire | P5-04 | 10 serrages sur la balle et 10 à vide : 20 verdicts justes. Seuil à mesurer, pas à deviner | `[B]` balle tenue : servo 6 à 94-95° pour 109° demandés, 10 fois sur 10 ; `error_string` de `grip_controller` le rend déjà | — | Hermes |
| P5-06 | Remplacer la balle de 8 cm de `mission.sdf` par une balle de 4 cm | à faire | — | l'objet de démonstration est saisissable : 4 cm contre 5,8 cm d'ouverture | `[B]` §3 du plan (8 cm = insaisissable) | — | Hermes |
| P5-07 | **Détection par description** (YOLOE-26) | en cours : intégrée, mesurée en simulation seulement | P5-03 | sur 100 images annotées de la simulation, puis 100 du robot : rappel et fausses détections au moins aussi bons que YOLOv5s sur ses classes, et 8 objets sur 10 trouvés par une phrase ; latence mesurée sur l'Orin NX. Même sortie `Detection2DArray`, `localisateur_3d` inchangé | `[B]` 2027-01-02 : balle rouge 66/70, 0 fausse, en 960 pixels (`docs/conception/P5-07-detection-par-description.md`) ; comparaison à YOLOv5s et images du robot à faire ; `[B]` YOLO26x : environ 27 ms sur Orin NX 16 Go selon Ultralytics ; YOLOE-26 non mesuré. Licence à vérifier avant diffusion | — | Hermes |

## Étape 6 — Mission complète

Démonstration de fin : « trouve la balle rouge et rapporte-la ».

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P6-01 | Hermes enchaîne exploration, détection, saisie, retour | à faire | toutes les précédentes | la phrase ci-dessus réussie 3 fois sur 5, journal et vidéo | — | — | Hermes |
| P6-02 | Mémoire de ce qui a été appris entre deux missions | à faire | P6-01 | une carte et une pose d'objet réutilisées sans recartographier | — | — | Hermes |
| P6-03 | **Hermes lit les enregistrements ROS** par MCP | à faire | — | chaque essai enregistre un rosbag borné ; un outil en **lecture seule** donne topics, cadences, trous et extraits. Validé sur 5 pannes connues du projet : 4 causes retrouvées sur 5, chacune citant topic et horodatage | pannes de référence : bras muet (format des servos), course de réservation, IMU hors TF, `/odom` absente, mort du nœud d'état | — | Hermes |

## Étape 7 — Conversation en direct

Démonstration de fin : une conversation de cinq minutes en français, en simulation, où l'opérateur
envoie le robot quelque part, l'interrompt, pose une question, puis l'arrête à la voix.
Conception : [`architecture/conversation-directe.md`](architecture/conversation-directe.md).
Hermes n'est pas remplacé : la conversation est un étage rapide à part.

| ID | Tâche | Statut | Dépend de | Critère | Preuve | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P7-01 | Mesurer le mode vocal d'Hermes, comme témoin | à faire | — | délai fin de phrase -> premier son sur 50 tours en français | — | — | opérateur |
| P7-02 | Jeton MCP « conversation » à outils limités | à faire | P2-01 | un outil hors liste est refusé **par le serveur** ; 30 phrases piégées, 0 passage | aujourd'hui, un seul jeton ouvre les 12 outils | — | Hermes |
| P7-03 | « Stop » local : micro, transcription, `/sentinel/transcript` | à faire | P2-01 | 20/20 arrêts en silence et 20/20 pendant que le robot parle, 0 faux arrêt en 30 min, Internet débranché | `clawbot_sentinel/sentinel_node.py`, `on_transcript` : la conversion en arrêt existe | — | Hermes |
| P7-04 | Harnais minimal, d'abord au **clavier** | à faire | P7-02 | 20 dialogues scénarisés : bon outil, pas de « c'est fait » avant le succès mesuré | — | — | Hermes |
| P7-05 | Comparer les moteurs A (en ligne) et B (local) | à faire | P7-04, décision 6 | médiane < 1,0 s, 95e centile < 2,0 s, coupure de parole < 0,3 s | — | — | Hermes |
| P7-06 | Événements de mission et relais `demander_a_hermes` | à faire | P7-04 | le robot annonce seul la fin ou l'échec ; la conversation continue pendant qu'Hermes cherche | — | — | Hermes |

---

## Écarts avec le plan de cartographie fourni, et ce qui les corrige

Le plan de l'opérateur (2027-01-01, base `v3-plan` @ `3ef6dde`) annonce des résultats mesurés
sur un banc séparé. Ils sont repris ici comme `[B]`, avec trois corrections que les mesures de
ce dépôt imposent :

| Affirmation du plan | Ce que la mesure du dépôt montre | Source |
|---|---|---|
| « Rotation de la base : 0,1 / 0,3 / 1,0 rad/s demandés et obtenus » | **confirmé** : 0,00 % d'écart sur la vitesse établie aux trois consignes, −1,16 % au plus sur la moyenne ; et, avec S1 dans la boucle, 6 essais de ±1,57 rad conformes à ±1,9 % | `[P]` `preuves/2027-01-01-rotation/b7b8/`, `rotG-02`, `rotD-02` |
| « Carte 2D : pièce de 6 × 6 m couverte en ~90 s, 33,6 m² libres » | non rejoué ici ; l'essai du plan ne met **pas** S1 dans la boucle (`/cmd_vel/nav` allait aux roues), donc il ne prouve pas P3-03 | `[B]` §1 |
| « MoveIt simulé : 4 mouvements sur 4, écart max 0,0095 rad » | **confirmé** ici : 4 buts sur 4, écart max 0,00951 rad | `[P]` `b10-moveit.json` |
| « Cinq doigts sur six ne bougeaient jamais » (défaut) | corrigé et **vérifié** : six articulations bougent, 0,8 rad d'amplitude, écart 0,0 | `[P]` `b9-pince.json` |

Deux affirmations du plan restent **non contredites et non confirmées** : la balle de 4 cm
saisissable à 0,23–0,32 m du sol, et l'insaisissabilité d'une balle de 8 cm. Elles dépendent
de P2-05 (hauteur réelle du sol) et ne seront admises qu'après cette mesure.

---

## Décisions attendues de l'opérateur

1. **Sudoers d'exploration.** Une capacité `exploration` pilotable par Hermes exige de
   modifier `deploy/sudoers/clawbot-capabilities`. Le fichier actuel autorise déjà
   `systemctl start|stop` sur `clawbot-slam` et `clawbot-nav2`, mais **pas** d'unité
   d'exploration. Sans décision, l'unité se démarre à la main.
2. **SRDF partagé.** Les trois exemptions du SRDF concernent aussi le robot réel. Elles
   portent sur des pièces liées mécaniquement ; aucune protection entre la pince et le bras
   n'est retirée. Accord explicite demandé avant de s'en servir sur le robot.
3. **Objet de démonstration.** Balle orange de 4 cm sur un support de 10 cm — à valider.
4. **Jeton d'armement S1.** Hermes ne le crée pas : il le demande. Il en faut un pour P3-03.
5. **Périmètre de la publication.** `feat/carto-prehension` porte 68 commits non fusionnés (`git rev-list --count github/main..feat/carto-prehension`) ;
   toute demande de revue vers `main` les inclut. Décider si l'on publie d'abord `main`, ou si
   la revue porte sur l'ensemble.
6. **Conversation en direct.** La voix et les images peuvent-elles sortir de la maison ? Micro de
   départ, et carte graphique de la station : voir `architecture/conversation-directe.md`.

## Proposition à valider — P2-01, un seul noeud pour l'armement, l'etat et le permis

**Rien n'est codé.** Cette section décrit ce qui serait fait ; l'opérateur valide avant.

### Ce que la chaîne fait aujourd'hui, mesuré sur le robot le 2027-01-01

| Maillon | Editeur | Abonné |
|---|---|---|
| `/servo_ctrl` | `clawbot-joy-teleop` (1) | `base_driver` **actuel** (code `4bed855`) |
| `/arm/servo_cmd_req` | aucun (le contrôleur de bras est arrêté) | personne |
| `/arm/servo_cmd_safe` | **aucun** | `base_driver` **nouveau** (code `9f6bc79`) |
| `/safety/state` | **aucun** | 3 |
| `/safety/reflex_permit` | **aucun** | 1 (le réflexe S1) |

Deux éditeurs se disputent `/cmd_vel_safe` : `clawbot_safety/arbitrator.py:110` et
`s1_reflexes/src/reflex_translation_node.cpp:110`. La décision C04 a tranché en faveur du
réflexe et retiré l'arbitre de la capacité `base` ; son unité n'est plus dans
`/etc/systemd/system`, donc `systemd` la voit **`not-found`**.

Conséquence à la première bascule : `base_driver` n'écoute plus que `/arm/servo_cmd_safe`, que
personne n'écrit ; `clawbot-arm-guard` a `Requires=clawbot-safety-arbitrator.service` et ne peut
donc pas démarrer ; `clawbot-director` a la même exigence et ne redémarrera plus, ni au boot. **Le
bras, manette comprise, devient muet.**

### La solution proposée, une seule

Extraire de `arbitrator.py` un noeud unique, `clawbot_safety/authority_node.py`, lancé par une
unité `clawbot-safety-state.service` :

- il publie **`/safety/state`** à 20 Hz (latched), **`/safety/reflex_permit`** à 20 Hz avec une
  validité de 0,25 s, et **`/safety/hold`** ;
- il **ne publie pas `/cmd_vel_safe`** : le réflexe S1 reste le seul éditeur de la consigne de
  vitesse, exactement comme C04 l'a décidé ;
- il garde les entrées de l'arbitre : `/safety/estop`, `/safety/complete_pbit`, `/joy`, `/odom`,
  `/scan`, `/voltage` — c'est-à-dire le PBIT, le latch de défaut et la surveillance d'énergie.

Puis trois changements d'unités, et rien d'autre :

| Unité | Aujourd'hui | Devient |
|---|---|---|
| `clawbot-director.service` | `Requires=clawbot-safety-arbitrator.service` | `Requires=clawbot-safety-state.service` |
| `clawbot-arm-guard.service` | `Requires=clawbot-safety-arbitrator.service ros2-driver-node.service` | `Requires=clawbot-safety-state.service ros2-driver-node.service` |
| `clawbot-joy-teleop` | publie `/servo_ctrl` | publie `/arm/servo_cmd_req`, donc passe par le garde comme le contrôleur de bras |

`clawbot-safety-arbitrator.service` reste dans le dépôt, **non installée et non activée** : ses
deux fonctions sont séparées, l'autorité de vitesse est au réflexe, l'état et le permis au nouveau
noeud, et aucun des deux ne peut publier `/cmd_vel_safe`.

### Ce que la solution ne retire pas

Aucun seuil, aucune tolérance, aucun cône, aucun latch. Le PBIT, `FAULT_LATCHED`, l'arrêt d'urgence
et la coupure de la base restent là où ils sont. Le bras gagne au contraire une protection qu'il
n'a pas aujourd'hui : il passera par `arm_guard`, qui n'est pour l'instant même pas installé.

### Le test qui doit échouer

`tests/test_unites_coherentes.py`, sans ROS ni robot, sur les fichiers `services/*.service` :

1. tout `Requires=` et tout `After=` doit désigner une unité **présente dans le dépôt** — aujourd'hui
   un `Requires=` vers une unité supprimée passe inaperçu ;
2. toute unité exigée doit figurer dans la liste installée par le déploiement — c'est le cas qui a
   produit `not-found` ;
3. **une seule unité peut déclarer l'autorité d'un topic exclusif** (`/cmd_vel_safe`,
   `/safety/state`, `/safety/reflex_permit`) : deux déclarations, et le test échoue. C'est la règle
   qui aurait attrapé l'arbitre et le réflexe publiant tous deux `/cmd_vel_safe`.

Le test échoue sur l'arbre d'aujourd'hui, ce qui est le but : il décrit l'état à corriger.

## Défauts ouverts

| Défaut | Ce qui est constaté | Ce qui manque |
|---|---|---|
| **Permis de mouvement sans éditeur** | `/safety/reflex_permit` : 0 éditeur, 1 abonné ; `/safety/state` : 0 éditeur ; `clawbot-safety-arbitrator` inactif. Seule une dérogation de 120 s autorise un mouvement réel | un nœud unique armement + état + permis (P2-01) |
| **`rear_m = 0,0`** | vrai dans tous les cycles, même avec 2,8 m libres derrière | instruire la mesure arrière (P1-04) |
| **Hauteur du sol** | modèle 7,6 cm, mesure de novembre 6,4 cm | une mesure datée (P2-05) ; 12 mm d'écart suffisent à planter les doigts dans le sol |
| **Écart de 77 mm sur la pince** | modèle (x 0,175 ; z 0,227), relevé opérateur (x 0,190 ; z 0,304) | zéros des servos 3 et 4, longueurs réelles des segments (P2-09) |
| **Deux descriptions du robot** | `urdf/clawbot.urdf.xacro` (simulation, RViz, MoveIt) et `urdf/clawbot_x3plus.urdf` (robot, SRDF, tests) sont maintenus en parallèle. Les cinq articulations du bras ont mêmes origines, axes et limites ; les divergences relevées sont la borne haute de `grip_joint` (0,03 rad en simulation, 0 côté robot) et l'ajout de `astra_optical_joint` | supprimer l'un des deux, ou tester leur égalité |
| **Arbre du robot sali** | corrigé le 2027-01-01 : le Jetson est passé de `4bed855` (HEAD détaché, 1 fichier modifié, 6 entrées non suivies) à **`feat/carto-prehension` @ `9f6bc79`, arbre propre**, après sauvegarde dans `/home/jetson/sauve-20270101-1927`. La décision C04 sur les capacités était déjà dans la branche. Reste : `s1_reflexes/` n'était pas la copie publiée (1 fichier d'écart, la trace de démarrage de `8d50b83`) — la compilation est faite, le **redémarrage du service** demande l'opérateur | `sudo systemctl restart clawbot-reflexes.service` (P1-05) |
| **Rotation par goal** | résolu en simulation le 2027-01-01 : 6 essais, 3 par sens, **6/6 conformes** à ±1,9 %, **zéro `invalid_input`**, inclinaison maximale 0,45° pour un seuil de 12°. L'échec de `dir-tourneG-01` datait d'avant le correctif de châssis `712d3ff` | rien à corriger côté simulation ; reste à le refaire **sur le robot** avec le jeton (P3-03) |
| **Bras muet après redémarrage du pilote** | le `base_driver` de `9f6bc79` n'écoute plus que `/arm/servo_cmd_safe` (`base_driver.py:146`) ; ni `clawbot-arm-guard` (absent de `/etc`, et il exige l'arbitre `not-found`) ni aucun autre nœud ne publie ce topic. `[M]` : `/arm/servo_cmd_safe` 0 éditeur, 1 abonné. La manette est orpheline de la même façon : elle publie `/servo_ctrl`, que plus personne n'écoute | le nœud unique + la manette vers `/arm/servo_cmd_req` (P2-01) |
| **`clawbot-director` contre S1** | son unité installée porte `Requires=clawbot-safety-arbitrator.service`, que systemd voit **`not-found`** (`LoadState=not-found`, l'unité n'est plus dans `/etc`). Il tourne encore parce qu'il a démarré le 2026-12-31 18:04, avant la suppression. Au prochain redémarrage **et au boot**, il ne démarrera pas | même correction (P2-01) |
| **Exploration : 4 essais sur 5** | quatre essais complets et conformes (couverture 96,9 à 97,7 %, 0 contact, 0 refus S1, retour atteint à 10-12 cm près), le cinquième mort au démarrage sur une erreur interne de `rclpy` (`take_message`) qui a tué deux nœuds Python sans lien entre eux. La couverture est élevée dès le premier scan : la pièce de 6 × 6 m est entièrement vue par un lidar de 8 m, donc cet indice ne mesure pas l'exploration | relancer l'essai 5 ; et, pour un critère d'exploration honnête, un monde où le lidar ne voit pas tout |
| **Commits P15 absents de `feat`** | un seul commit de `4bed855` manque à `feat` : `4bed855` lui-même, qui ajoute au **racine** du dépôt le dossier du problème de rechargement de carte (`2026-12-08-fiche-rechargement-carte.md`, 327 lignes), deux copies du même bilan de prompts P15 à P24 (499 et 675 lignes, la seconde étant la plus complète) et `bilan_robot_2026-12-08.zip` (53 Ko). Aucun code, aucune configuration : l'effet sur `clawbot-slam` au prochain démarrage est **nul**, son YAML de paramètres est identique entre les deux commits. Conservé par le tag `archive-v2/jetson/deploye-avant-2027-01-01` | les verser sous `docs/legacy/` si l'on veut garder la trace dans `feat` (décision opérateur) |
| **Unités systemd symlinkées dans l'arbre** | 24 des 26 unités installées sont des **liens** vers `/home/jetson/clawbot/services/*.service`. Changer de branche change donc la définition des unités sans `daemon-reload` ; `clawbot-reflexes` et `clawbot-slam` sont déjà `NeedDaemonReload=yes`. Un `daemon-reload` ou un reboot chargera les unités de `9f6bc79` | décider de la bascule des unités en même temps que du redémarrage (opérateur) |

## Après HIL — calibrations du robot réel

Ces tâches sont les seules qui exigent un geste sur le robot. Elles ne bloquent ni la
simulation ni le HIL, et elles sont donc **rangées après** : les faire maintenant
coûterait du temps d'opérateur sans débloquer une seule ligne de code.

| ID | Tâche | Statut | Dépend de | Critère | Preuve / constat | Commit | Acteur |
|---|---|---|---|---|---|---|---|
| P2-05 | Mesures robot sans rouler : hauteur du sol sous `base_link` | à faire | — | valeur datée, avec l'écart au modèle 7,6 cm expliqué | modèle : 7,6 cm (`/tf_static`) ; mesure de novembre : 6,4 cm | — | opérateur |
| P2-06 | Mesures robot : damier devant l'Astra et devant la caméra du poignet | à faire | — | distorsion et focale du poignet connues à 5 % près | focale du poignet estimée entre 700 et 2 400 px, jamais mesurée | — | opérateur |
| P2-07 | Mesures robot : recalage profondeur vers couleur | à faire | P2-06 | erreur de reprojection < 2 px sur 20 points | jamais mesuré | — | opérateur |
| P2-08 | Mesures robot : netteté de la caméra du poignet à 20, 30, 40, 50 cm | à faire | P2-06 | une distance de netteté utilisable pour la seconde mesure, ou la conclusion « optique fixe inutilisable » | jamais mesuré ; si l'échec est confirmé, la sortie est un capteur de distance courte portée (type VL53L1X) | — | opérateur |
| P2-09 | Mesures robot : zéros mécaniques des servos 3 et 4 | à faire | — | l'écart de 77 mm entre modèle et relevé est expliqué | `[J]` 2026-12-31 : point de préhension modèle (x 0,175 ; z 0,227) contre relevé (x 0,190 ; z 0,304) | — | opérateur |
