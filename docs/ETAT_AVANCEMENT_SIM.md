# État d'avancement — Clawbot X3 en simulation (YOLOE-26 + saisie autonome)

**Dépôt :** `/home/omar/ws-sim`  
**Branche :** `feat/sim-yolo26e-saisie` (créée depuis `nuit/2027-01-02` @ `9fb6b74`)  
**Dernière mise à jour :** 2027-01-02 14:42:38 CET  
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
| **Étape 0 — Départ** | `fait` | 2027-01-02 14:42 / 2027-01-02 14:45 | **977 tests, 0 échec**, 0 erreur, 18 ignorés (1m33s) ; journaux copiés dans `.nuit/journaux-campagne/` | 0 test en échec | `./clawbot test` | *(commit étape 0)* | — |
| **Étape 1 — Régression nav S1** | `en cours` | 2027-01-02 14:45 / — | Analyse `nav-1.log` : 17/17 buts affichent `current location (0.00, 0.00)` | 10/10 < 15 cm, 3/3 annulations, 3/3 arrêts, hors pièce refusé en tête | `scripts/frontiere/nav-s1.sh` | — | Écrire `trace_nav.py`, lancer essais A/B (4 buts), prouver & corriger cause |
| **Étape 2 — Confirmer la prise** | `à faire` | — | — | 10/10 avec balle, 10/10 à vide, 0 mesure manquante | `scripts/frontiere/p508b.sh` | — | Retry `pose()`, `prise_confirmee()`, seuil config 103° |
| **Étape 3 — YOLOE-26 sur GPU** | `à faire` | — | — | 20/20 < 15 mm, 0 confusion rouge/verte, ≥ 3,4 détections/s | `scenario_objets_3d.py` | — | `Dockerfile.yoloe26`, build, tests GPU + 3D |
| **Étape 4 — Monde saisie & approche** | `à faire` | — | — | 10/10 approches sans contact (erreur Gazebo) | — | — | `mission_saisie.sdf`, mesure arrêt S1, approche 5 temps + tests |
| **Étape 5 — Actions `locate_object` & `pick`** | `à faire` | — | — | Tests verts + 10/10 saisies + 5/5 refus à vide | — | — | Skills, `capabilities_sim.yaml`, tests unitaires + SIM |
| **Étape 6 — Chaîne complète** | `à faire` | — | — | ≥ 8/10 saisies complètes, 2/2 négatifs, 0 violation S1 | `scripts/tests_sim/run_all_sim_tests.sh` | — | `scenario_attraper_balle.py`, 10+2 essais, script maître |
