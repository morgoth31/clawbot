# État d'avancement — Clawbot X3 en simulation (YOLOE-26 + saisie autonome)

**Dépôt :** `/home/omar/ws-sim`  
**Branche :** `feat/sim-yolo26e-saisie` (créée depuis `nuit/2027-01-02` @ `9fb6b74`)  
**Dernière mise à jour :** 2027-01-02 18:45 CET  
**But final :** en simulation, le robot repère la balle rouge (4 cm) avec YOLOE-26, s'approche, la saisit, la lève et la tient 2 s (**≥ 8/10**, **2/2** refus négatifs, 0 violation S1).

## Synthèse de départ (avant modifications)

### Ce qui fonctionne (mesuré)
- **Compilation & tests unitaires :** 977 tests, 0 échec, 18 ignorés (campagne `2027-01-02-13h18`).
- **Démarrage Gazebo + pile ROS 2 :** 30/30 démarrages verts, RTF ~0,92–0,93, `/scan` ~9,2 Hz, `/odom` ~27,5 Hz.
- **Déplacements base & rotations S1 :** translations 0,30 m / 1,00 m précises, rotations ±1,57 rad 6/6 à ±1,9 %.
- **Protections S1 & coupure moteurs :** `mcu_simule` 3/3 (0,47–0,51 s), HIL à blanc 12/12 + coupures réseau 3/3.
- **Bras MoveIt & pince (base déjà placée) :** MoveIt 4/4 (< 0,01 rad), saisie 9/10 tenues (+ 1 pose balle illisible, 0 perdue).

### Ce qui ne fonctionne pas / manque
- **Régression `navigate_to` (S1) :** 0/10 dans `campagne-2027-01-02-13h18` (tous en `TIMEOUT` 120 s après but hors pièce en tête) vs 9/10 précédemment.
- **Confirmation de prise (P5-08) :** 2 lectures de pose illisibles sur 20 dans Gazebo ; fonction pure `prise_confirmee(angle)` et seuil configurable (103° SIM) absents.
- **YOLOE-26 sur GPU station :** `torch`, `ultralytics`, `CLIP` et poids (`yoloe-26s-seg.pt`, `mobileclip2_b.ts`) absents de l'image Docker `humble-carto`.
- **Monde `mission_saisie.sdf` & approche :** non créés ; distance d'arrêt S1 devant le support de 12 cm non mesurée.
- **Actions `locate_object` et `pick` :** absentes de `clawbot_executive` ; capacité `arm` absente de `capabilities_sim.yaml`.
- **Chaîne complète (`scenario_attraper_balle.py`) :** non écrite ni testée.

## Tableau d'avancement des étapes

| Étape | Statut | Début / Fin | Résultat mesuré | Critère | Commande | Commit | Reste à faire |
|---|---|---|---|---|---|---|---|
| **Étape 0 — Départ** | `fait` | 2027-01-02 14:42 / 2027-01-02 14:45 | **977 tests, 0 échec**, 0 erreur, 18 ignorés (1m33s) ; journaux copiés dans `.nuit/journaux-campagne/` | 0 test en échec | `./clawbot test` | `09963d9` | — |
| **Étape 1 — Régression nav S1** | `fait` | 2027-01-02 14:45 / 2027-01-02 16:15 | Cause prouvée : `/odom_brut` muet (pont lancé avant `poser_robot.sh`) + covariances `/odom_raw` nulles (rejet EKF). Corrigé (`OnProcessExit` + `covarier_odom`). Résultat : **10/10 buts** (max 11,6 cm ≤ 15 cm), **3/3 annulations**, **3/3 arrêts**, hors pièce refusé en tête, **978 tests verts** | 10/10 < 15 cm, 3/3 annulations, 3/3 arrêts, hors pièce refusé en tête | `bash scripts/frontiere/nav-s1b.sh` | `11a2b10` | — |
| **Étape 2 — Confirmer la prise** | `fait` | 2027-01-02 16:16 / 2027-01-02 16:31 | **10/10** tenues reconnues (96–97°), **10/10** absences reconnues à vide (109°), **0 mesure manquante**, 0 violation bras ; `prise_confirmee()` + `saisie_sim.yaml` (seuil 103°) + 4 tests unitaires verts | 10/10 avec balle, 10/10 à vide, 0 mesure manquante | `bash scripts/frontiere/p508b.sh` | `b930440` | — |
| **Étape 3 — YOLOE-26 sur GPU** | `fait` | 2027-01-02 16:32 / 2027-01-02 16:41 | Image `humble-yoloe26` (RTX 4060 Ti, CUDA 12.6, `numpy 1.26.4`, SHA-256 OK) ; Test 1 `--network none` OK (**9,75 ms** en 960 px) ; Test 2 Gazebo : **20/20** (médiane **4,6 mm**, max **5,6 mm** ≤ 15 mm), **4,78 Hz** ≥ 3,4 Hz, 0 confusion rouge/verte | 20/20 < 15 mm, 0 confusion rouge/verte, ≥ 3,4 détections/s | `bash scripts/tests_sim/test_01_yoloe26_gpu.sh && bash scripts/tests_sim/test_02_perception_3d.sh` | `d3c96db` | — |
| **Étape 4 — Monde saisie & approche** | `fait` | 2027-01-02 16:42 / 2027-01-02 17:04 | Arrêt S1 devant support 12 cm : **3/3** dans `[0,28; 0,40] m` (`dist_balle = 0,3016–0,3036 m`) ; 7 tests unitaires verts ; **10/10** approches conformes dans Gazebo (`x = 0,343–0,352 m`, `|y| ≤ 0,015 m`, **0 contact**) | 10/10 approches sans contact (erreur Gazebo) | `bash scripts/tests_sim/mesure_arret_support.sh && bash scripts/tests_sim/test_03_approche_10.sh` | `73198bf` | — |
| **Étape 5 — Actions `locate_object` & `pick`** | `fait` | 2027-01-02 17:04 / 2027-01-02 17:28 | **998 tests verts** (0 échec) ; capacité `arm` SIM active ; `pick` via `/clawbot/execute_skill` : **10/10** saisies avec balle (96–97°, levée 55–67 mm) + **5/5** refus à vide (`GRASP_NOT_CONFIRMED`, 109°) | Tests verts + 10/10 saisies + 5/5 refus à vide | `./clawbot test && bash scripts/tests_sim/test_04_pick_action.sh` | `40d8344` | — |
| **Étape 6 — Chaîne complète** | `fait` | 2027-01-02 17:29 / 2027-01-02 18:45 | **8/10** saisies complètes (levée Gazebo 55,2–63,7 mm tenue 2 s, servo 6 96–101° ; échecs classés : #2 `DEPART_EFFECT_NOT_VERIFIED`, #7 `nav2_timeout`), **2/2** négatifs refusés (`aucune_balle`, `balle_verte`), **0 contradiction** juges, **998 tests verts** | ≥ 8/10 saisies complètes, 2/2 négatifs, 0 violation S1 | `bash scripts/tests_sim/test_05_attraper_balle_e2e.sh` / `bash scripts/tests_sim/run_all_sim_tests.sh` | *(commit étape 6)* | — |
