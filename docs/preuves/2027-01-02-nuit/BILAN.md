# Bilan de la nuit du 2 janvier 2027

Plan exécuté : `PLAN-DE-NUIT-HERMES.md` (03 h 30 → 10 h). Autorisation Jetson : **non** — bloc 9 interdit.
Branche : `nuit/2027-01-02`. Base : `feat/carto-prehension` @ `1c7b91c` + corrections de la nuit.

| Bloc | Début, fin | Résultat mesuré / critère | Commit | Preuve | Reste à faire |
|---|---|---|---|---|---|
| 0 — État des lieux | 03 h 25 → 03 h 35 | disque 360 Go libres ; 10 images clawbot, aucune nouvelle ; charge 1,81 (5 min 5,16) ; GPU visible par Docker (CDI nvidia) ; aucun conteneur clawbot oublié ; jeton présent et non vide | b11c385 + commits harnais | ce fichier | — |
| 1 — `./clawbot pince` | 03 h 35 → 07 h 40 | **critère atteint sur les deux volets** : 3 démarrages sur 3 avec `"base_armee": true`, `hold=False` tenu 3 s, pose mesurée = pose demandée `[90,180,0,0,90,149]` ; puis **10 prises tenues sur 10** (montées 53,7 à 61,5 mm). Cause des échecs précédents, mesurée : rendu logiciel (RTF 0,052 → 0,95 avec la recette GPU de `commande_sil`), puis PBIT demandé sur mesures périmées (`complete_pbit` verrouille). Correctifs : rendu GPU sur les cinq commandes, attente des trois contrôleurs + `hold=False` tenu 3 s, budget 180 s nommant les mesures périmées, code de sortie de `preparer_transport_sim.py` conservé, bilan écrit dans `saisie.json` | e3255dc, 799ed40, bc16783 | `tests/frontiere/pince/saisie.json`, `tests/frontiere/demarrages/essais.txt` | — |
| 2 — `navigate_to` avec S1 | 08 h 05 → 08 h 40 | **échec, non rejoué** : les 17 essais (10 buts, 3 annulations, 3 arrêts, 1 hors pièce) rendent `capacité navigation inactive` et aucun but n'est parti. Le harnais est conforme au lancement (plus de second gestionnaire, attente de `/navigate_to_pose`, `/safety/estop` en TRANSIENT_LOCAL) ; c'est la chaîne de capacités qui ne s'active pas. Diagnostic : `base` est **ACTIVE** ; les maillons suivants sont `lidar` (`/scan` ≥ 8 Hz), `mapping` (`/map`, mesuré 0,5 Hz) puis `navigation`. Ce qui manque : l'état complet des capacités (la sortie a été tronquée par le terminal) pour nommer le maillon bloquant | 799ed40 | `tests/frontiere/nav-s1/nav_s1.json`, `tests/frontiere/diag-capacites/` | relire `/clawbot/capabilities/state` en entier et corriger le maillon ; aucun essai de navigation n'a été mesuré, le critère « 15 cm du but demandé » reste **non évalué** |
| 5 — Carte moteurs simulée |03 h 55 → 04 h 10 | nœud `mcu_simule` écrit : délai **lu** dans `cmd_timeout_s`, compté en temps réel, zéro transmis une seule fois ; 6 tests écrits | 356bccc, 799ed40 | `clawbot_sim/clawbot_sim/mcu_simule.py`, `clawbot_sim/test/test_mcu_simule.py` | exécuter les tests, puis l'essai « S1 tué pendant un trajet » |
| 3 — P5-08, confirmer la prise | 07 h 45 → 08 h 00 | **partiel, sonde défectueuse** : le premier essai rend un servo 6 à **95** après fermeture, après levée et 2 s plus tard (stable) ; les neuf suivants rendent `None`, c'est-à-dire aucune mesure d'angles reçue. Mesures exploitables : 1/10 avec balle, 0/10 à vide (attendu). Cause probable, non prouvée : la balle est recréée à chaque essai sans être retirée (`creer_balle` crée un objet NEUF), donc l'essai sort avant les relevés suivants | à venir | `tests/frontiere/p508/p508.json` | corriger la sonde et rejouer les 20 essais ; **aucun seuil proposé**, la série est incomplète |
| 6 — Conteneur HIL | 04 h 00 → 04 h 15 | `hil/Dockerfile`, `hil/entree.sh`, `hil/preuve_isolation.sh`, `hil/cyclonedds-hil.xml` écrits ; `bash -n` vert sur les deux scripts, XML valide ; les trois corrections du plan appliquées (pas de `ROS_AUTOMATIC_DISCOVERY_RANGE`, `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`, interface `eno1` imposée) | 356bccc | `hil/` | construire l'image sous un nom neuf, lancer la preuve d'isolation |

## Réserve (sans Gazebo)

| Sujet | État | Preuve |
|---|---|---|
| P1-06 — servo qui répond `-1` publié invalide | **déjà satisfait** : `angles_depuis_joints` rend six `-1` pour tout échantillon invalide (joint absent, doublon, taille incohérente, valeur non finie ou hors plage), et six tests le couvrent | `clawbot_sim/clawbot_sim/etat_bras_sim.py:37`, `clawbot_sim/test/test_etat_bras_sim.py` |
| P1-04 — `rear_m` toujours à 0 | **cause non prouvée, mesure manquante** : `rear_m` est calculé par `degagement_directionnel(balayage, π, 0,35)` puis `max(0, portée − retrait)` avec `retrait = lidar_x − xmin` ; à la différence de `front`, `left` et `right`, il n'utilise pas `portee_min_secteur`. Un `rear_m` nul signifie soit « portée ≤ retrait », soit « aucune mesure dans le cône ». Ce qui manque : passer un scan synthétique au nœud et lire la ligne JSON produite | `s1_reflexes/src/reflex_translation_node.cpp:279`, `s1_reflexes/include/s1_reflexes/distance.hpp:102` |
| P4-03 — portée minimale de l'Astra | **fait** : `--portee-min-astra` (défaut 1,15 m) règle le `<near>` de la caméra `astra` du SDF généré ; quatre tests, dont un qui vérifie que la caméra `astra_rgb` n'est pas touchée | `clawbot_sim/scripts/generer_modele.py`, `clawbot_sim/test/test_portee_astra.py` |
| Action « saisir » — page de conception | **fait** | `docs/conception/action-saisir.md` |
| P6-03, P0-01 | non commencés cette nuit | — |

## Décisions et écarts
- **Bloc 6, écart assumé** : le code n'est **pas** compilé dans l'image. Les paquets `clawbot_*`
  viennent du dépôt monté en lecture seule, et l'image ne porte que la pile ROS. Compiler dans
  l'image aurait figé une copie du code dans une couche : le conteneur n'aurait plus tourné le
  code du dépôt, et la preuve « arbre en lecture seule » aurait été vraie mais trompeuse.
- **Réserve 1 (P1-06)** : déjà satisfaite à cette date — `angles_depuis_joints` rend six `-1`
  pour tout échantillon invalide (`clawbot_sim/clawbot_sim/etat_bras_sim.py:37`) et six tests
  couvrent le cas (`clawbot_sim/test/test_etat_bras_sim.py`). Rien à coder ; la publication
  passe par ce seul point d'appel. À confirmer côté robot quand le bus répondra `-1` pour de vrai.
