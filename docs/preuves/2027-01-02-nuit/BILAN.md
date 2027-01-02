# Bilan de la nuit du 2 janvier 2027

Plan exécuté : `PLAN-DE-NUIT-HERMES.md` (03 h 30 → 10 h). Autorisation Jetson : **non** — bloc 9 interdit.
Branche : `nuit/2027-01-02`. Base : `feat/carto-prehension` @ `1c7b91c` + corrections de la nuit.

| Bloc | Début, fin | Résultat mesuré / critère | Commit | Preuve | Reste à faire |
|---|---|---|---|---|---|
| 0 — État des lieux | 03 h 25 → 03 h 35 | disque 360 Go libres ; 10 images clawbot, aucune nouvelle ; charge 1,81 (5 min 5,16) ; GPU visible par Docker (CDI nvidia) ; aucun conteneur clawbot oublié ; jeton présent et non vide | b11c385 + commits harnais | ce fichier | — |
| 1 — `./clawbot pince` | 03 h 35 → 07 h 20 | **critère atteint** : préparation `{"base_armee": true, "ok": true}`, pose mesurée = pose demandée `[90,180,0,0,90,149]`, et **10 prises tenues sur 10** (`saisie.json`, montées 53,7 à 61,5 mm). Cause des échecs précédents, mesurée : rendu logiciel (RTF 0,052 → 0,95 avec la recette GPU de `commande_sil`), puis PBIT demandé sur mesures périmées (`complete_pbit` verrouille). Correctifs : rendu GPU sur les cinq commandes, attente des trois contrôleurs + `hold=False` tenu 3 s avant le PBIT, budget 180 s nommant les mesures périmées, code de sortie de `preparer_transport_sim.py` conservé, bilan des essais écrit dans `saisie.json` | e3255dc, 799ed40 | `tests/frontiere/pince/saisie.json`, `saisie.log`, `sim.log` | 3 démarrages sur 3 armés : en cours |
| 5 — Carte moteurs simulée | 03 h 55 → 04 h 10 | nœud `mcu_simule` écrit : délai **lu** dans `cmd_timeout_s`, compté en temps réel, zéro transmis une seule fois ; 6 tests écrits | 356bccc, 799ed40 | `clawbot_sim/clawbot_sim/mcu_simule.py`, `clawbot_sim/test/test_mcu_simule.py` | exécuter les tests, puis l'essai « S1 tué pendant un trajet » |
| 6 — Conteneur HIL | 04 h 00 → 04 h 15 | `hil/Dockerfile`, `hil/entree.sh`, `hil/preuve_isolation.sh`, `hil/cyclonedds-hil.xml` écrits ; `bash -n` vert sur les deux scripts, XML valide ; les trois corrections du plan appliquées (pas de `ROS_AUTOMATIC_DISCOVERY_RANGE`, `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`, interface `eno1` imposée) | à venir | `hil/` | construire l'image sous un nom neuf, lancer la preuve d'isolation |

## Décisions et écarts

- **Bloc 6, écart assumé** : le code n'est **pas** compilé dans l'image. Les paquets `clawbot_*`
  viennent du dépôt monté en lecture seule, et l'image ne porte que la pile ROS. Compiler dans
  l'image aurait figé une copie du code dans une couche : le conteneur n'aurait plus tourné le
  code du dépôt, et la preuve « arbre en lecture seule » aurait été vraie mais trompeuse.
- **Réserve 1 (P1-06)** : déjà satisfaite à cette date — `angles_depuis_joints` rend six `-1`
  pour tout échantillon invalide (`clawbot_sim/clawbot_sim/etat_bras_sim.py:37`) et six tests
  couvrent le cas (`clawbot_sim/test/test_etat_bras_sim.py`). Rien à coder ; la publication
  passe par ce seul point d'appel. À confirmer côté robot quand le bus répondra `-1` pour de vrai.
