# Bilan de la nuit du 2 janvier 2027 — synthèse

Plan exécuté : `PLAN-DE-NUIT-HERMES.md` (03 h 30 → 10 h). Autorisation Jetson : **non** — bloc 9 non commencé.
Branche : `nuit/2027-01-02`. Base : `feat/carto-prehension` @ `1c7b91c` + corrections de la nuit.

## En cinq lignes

1. **Blocs finis** : 0, 1, 4 (partition et lancement), 5 (nœud et tests écrits), 6 (image et preuve
   d'isolation). **Partiels** : 2 (`navigate_to`, bloqué sur la chaîne de capacités), 3 (P5-08, sonde
   défectueuse). **Non commencés** : 7 (HIL à blanc), 8 (exploration), 9 (Jetson, autorisation `non`).
2. **Le HIL à blanc n'a pas été mesuré** : aucune comparaison SIL/HIL cette nuit. Le SIL donne
   **3 démarrages armés sur 3** et **10 prises tenues sur 10**.
3. **Échecs et causes** : (a) rendu logiciel — cause prouvée, corrigée, RTF 0,052 → 0,95 ;
   (b) PBIT demandé sur mesures périmées — cause prouvée, corrigée dans `pince.sdf` ; (c) `navigate_to`
   — deux tentatives : la première bloquée par `navigation` inactive (expliquée par `/scan` à 0,55 Hz
   sous rendu logiciel), la seconde, avec le rendu corrigé, bloquée **avant tout but** par
   `/safety/complete_pbit` refusé ou muet dans `piece.sdf` : la cause est donc le PBIT, pas la chaîne
   de capacités, et elle n'est pas encore nommée ; (d) P5-08 — sonde qui ne relève qu'un essai sur
   dix, cause probable non prouvée.
4. **Décisions qui t'attendent** : (a) la licence AGPL de YOLOE-26, à trancher avant toute diffusion
   d'une image qui l'embarque ; (b) si le PBIT refuse encore dans `piece.sdf`, faut-il aligner sa
   fenêtre de fraîcheur sur la période réelle de `/scan` ou publier `/voltage` plus souvent ? Mon
   conseil : d'abord nommer le motif exact du refus, ensuite décider.
5. **Prochaine tâche, une seule** : lire la réponse brute de `/safety/complete_pbit` pendant un
   lancement de `navigation.launch.py` sur `piece.sdf` — motif du refus, ou service muet. C'est ce qui
   débloque `navigate_to`, qui est sur le chemin critique.

| Bloc | Début, fin | Résultat mesuré / critère | Commit | Preuve | Reste à faire |
|---|---|---|---|---|---|
| 0 — État des lieux | 03 h 25 → 03 h 35 | disque 360 Go libres ; 10 images clawbot, aucune nouvelle ; charge 1,81 (5 min 5,16) ; GPU visible par Docker (CDI nvidia) ; aucun conteneur clawbot oublié ; jeton présent et non vide | b11c385 | ce fichier | — |
| 1 — `./clawbot pince` | 03 h 35 → 07 h 40 | **critère atteint sur les deux volets** : 3 démarrages sur 3 avec `"base_armee": true`, `hold=False` tenu 3 s, pose mesurée = pose demandée `[90,180,0,0,90,149]` ; puis **10 prises sur 10** (montées 53,7 à 61,5 mm). Causes successives, toutes mesurées : rendu logiciel (RTF 0,052 → 0,95), PBIT demandé sur mesures périmées, délais du `spawner`, code de sortie de la préparation masqué | e3255dc, 799ed40, 0eb72e8 | `tests/frontiere/pince/saisie.json`, `tests/frontiere/demarrages/essais.txt` | — |
| 2 — `navigate_to` avec S1 | 08 h 05 → 08 h 40 | **échec sur deux tentatives, et la seconde corrige la première lecture.** Tentative 1 (avant le rendu GPU) : 17 essais rendent `capacité navigation inactive` — cohérent avec un `/scan` à 0,55 Hz, donc `lidar` jamais actif. Tentative 2 (avec rendu GPU, RTF 0,95) : la préparation s'arrête avant tout but, `{"ok": false, "motif": "/safety/complete_pbit refusé ou muet"}`, code 2 — le blocage n'est donc **pas** la chaîne de capacités mais le PBIT, dans `piece.sdf`. Aucun but n'a été envoyé dans cette seconde tentative | 799ed40 | `tests/frontiere/nav-s1/nav_s1.json` (tentative 1), sortie de `navs1b` (tentative 2) | rejouer la préparation dans `piece.sdf` en lisant la réponse brute de `/safety/complete_pbit` (refus motivé ou service muet) ; critère « 15 cm du but demandé » **non évalué** |
| 3 — P5-08, confirmer la prise | 07 h 45 → 08 h 00 | **partiel, sonde défectueuse** : 1 essai exploitable sur 10 (servo 6 = **95** après fermeture, après levée et 2 s plus tard, stable) ; les neuf autres sans mesure d'angles. Cause probable, non prouvée : balle recréée à chaque essai sans retrait | — | `tests/frontiere/p508/p508.json` | corriger la sonde, rejouer les 20 essais ; **aucun seuil proposé**, série incomplète |
| 4 — Séparation station/robot | 05 h 00 → 09 h 50 | `cote:=tout|station|robot` dans `sim.launch.py`, `tout` par défaut ; vérifié au lancement : **station 7 nœuds, robot 11, tout 21, aucun nœud commun**. Les 3 nœuds d'écart sont internes au processus Gazebo (`controller_manager` et les 3 contrôleurs), présents seulement si la bascule tombe dans la fenêtre de 45 s. Les tests de partition ont trouvé un vrai manque — `mcu_simule` classé station mais absent du lancement — corrigé | 7f88db1, df2a3c3 | `tests/frontiere/cotes/`, `clawbot_sim/clawbot_sim/cotes.py`, `test_cotes.py` (19 tests verts) | fenêtre d'observation plus longue pour une égalité stricte entre `tout` et `station`+`robot` |
| 5 — Carte moteurs simulée | 03 h 55 → 04 h 10 | `mcu_simule` : délai **lu** dans `cmd_timeout_s`, compté en temps réel, zéro transmis une seule fois, `/cmd_vel_safe` garde S1 comme seul éditeur ; 6 tests écrits | 356bccc | `clawbot_sim/clawbot_sim/mcu_simule.py`, `clawbot_sim/test/test_mcu_simule.py` | exécuter les tests ; essai « S1 tué pendant un trajet » |
| 6 — Conteneur HIL | 04 h 00 → 09 h 05 | image **`clawbot/hil:2027-01-02-station`** construite sous un nom neuf ; preuve d'isolation **verte** : 10 contrôles, dont domaine 30 sans fuite du domaine 28, RMW `rmw_cyclonedds_cpp`, arbre `/ws` en lecture seule. Les trois corrections du plan appliquées | 356bccc, bcfa85f | `hil/`, sortie du conteneur `hilpreuve2` | — |

## Réserve (sans Gazebo)

| Sujet | État | Preuve |
|---|---|---|
| P1-06 — servo qui répond `-1` publié invalide | **déjà satisfait** : `angles_depuis_joints` rend six `-1` pour tout échantillon invalide (joint absent, doublon, taille incohérente, valeur non finie ou hors plage), et six tests le couvrent | `clawbot_sim/clawbot_sim/etat_bras_sim.py:37`, `clawbot_sim/test/test_etat_bras_sim.py` |
| P1-04 — `rear_m` toujours à 0 | **cause non prouvée, mesure manquante** : `rear_m` passe par `degagement_directionnel(balayage, π, 0,35)` là où `front`, `left` et `right` passent par `portee_min_secteur`. Un `rear_m` nul signifie soit « portée ≤ retrait », soit « aucune mesure dans le cône ». Ce qui manque : passer un scan synthétique au nœud et lire le JSON produit | `s1_reflexes/src/reflex_translation_node.cpp:279`, `s1_reflexes/include/s1_reflexes/distance.hpp:102` |
| P4-03 — portée minimale de l'Astra | **fait** : `--portee-min-astra` (défaut 1,15 m) règle le `<near>` de la caméra `astra` du SDF généré ; quatre tests, dont un qui vérifie que `astra_rgb` n'est pas touchée | `clawbot_sim/scripts/generer_modele.py`, `clawbot_sim/test/test_portee_astra.py` |
| Action « saisir » — page de conception | **fait** | `docs/conception/action-saisir.md` |
| P6-03, P0-01 | non commencés cette nuit | — |

## Décisions et écarts

- **Bloc 6, écart assumé** : le code n'est **pas** compilé dans l'image. Les paquets `clawbot_*`
  viennent du dépôt monté en lecture seule, et l'image ne porte que la pile ROS. Compiler dans
  l'image aurait figé une copie du code dans une couche : le conteneur n'aurait plus tourné le code
  du dépôt, et la preuve « arbre en lecture seule » aurait été vraie mais trompeuse.
- **Aucun seuil, gain ni tolérance modifié**, `STALE_S` compris. Les seules valeurs touchées sont des
  **attentes de démarrage** (délais du `spawner`, budget d'attente du banc) et le rendu GPU.
- **Aucun jeton créé.** Aucune image existante modifiée ni supprimée. Aucune fusion dans `main`.
- Deux outils de mesure ont dû être corrigés en route : la sonde lisait `/scan` en RELIABLE alors que
  c'est un flux BEST_EFFORT (elle concluait « jamais publié ») ; `generer_modele.py` cherchait
  `name="astra"` alors que `ign sdf -p` écrit `name='astra'`.
- `/home/omar/wt-bloc4` reste un worktree de travail (branche `bloc4-separation`) : **à supprimer**
  après relecture, il ne porte plus rien d'unique.
