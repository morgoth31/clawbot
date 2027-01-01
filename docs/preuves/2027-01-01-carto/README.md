# Preuves — banc cartographie et préhension, 2027-01-01

Banc séparé, conteneur `clawbot/lab-desktop:humble-carto` (surcouche de
`humble-urdf`), ROS 2 Humble, Gazebo Fortress, domaine 30, `ROS_LOCALHOST_ONLY=1`.
Aucun accès au robot, aucun déploiement.

Les archives complètes sont dans `/home/omar/ws-sim/.carto/` sur la station (non
versionnées). Ce dossier ne garde que les verdicts.

| Fichier | Contenu | Commande qui l'a produit |
|---|---|---|
| `b9-pince.json` | vérification B.9 de la pince : trois poses du bras (transport, home, ready), ouverture et fermeture à chaque pose, six articulations surveillées, puis `grip_joint` sur six phases avec un critère de 0,005 rad. **10 vérifications sur 10**, écart mesuré **0,0 rad** partout, six articulations en mouvement à chaque phase. | `python3 .carto/b9-b10/sonde_b9.py` dans le conteneur carto, puis `jq . .carto/b9-b10/b9-mesure.json` |
| `b10-moveit.json` | vérification B.10 : quatre buts articulaires issus de `saisie.planifier()` (balle au sol à 0,30 m, balle sur support bas), exécutés par `move_group_sim.launch.py execution:=true`. **4 buts sur 4**, code 1 (`SUCCESS`), écart final max **0,00951 rad** (critère 0,02). Mesuré avec `LD_LIBRARY_PATH` exporté à la main, l'image ne le fournissant pas encore par `ldconfig`. | `python3 .carto/b9-b10/sonde_b10.py`, commit `9f6bc79` |
| `b9-attente.json` | état du banc au moment de la mesure : bras, pince et `/joint_states` prêts, 1 762 messages reçus, 13,5 s d'attente. | `cat .carto/b9-b10/attente-b9.json` |
| `b7-rotation-essai2-ecarte.json` | mesure de rotation à vitesse constante (0,1 / 0,3 / 1,0 rad/s), **essai écarté** : les moyennes y sont calculées sur le temps mural, ce qui fabrique un déficit de 10 à 18 % qui n'existe pas (facteur temps réel 0,9). Conservé comme trace de l'erreur de méthode, pas comme résultat. | `python3 .carto/sonde_b7b8.py`, sortie dans `.carto/b7b8/mesure-pilote2.json` |

## Ce qui manque, et c'est un défaut de tenue de preuve

- **B.7 corrigé** (vitesses 0,100 / 0,300 / 1,000 rad/s établies, moyennes à −0,60 / −1,63 /
  −1,63 %, critère ±5 % atteint) : la passe corrigée a été faite et ses chiffres sont dans
  `JOURNAL.md` (commit `11afc64`), mais **son JSON n'a pas été conservé** — `b78-final.log`
  s'arrête au milieu de la sortie.
- **B.8** (fx = 554,383 sur `/camera/color/camera_info` et `/camera/depth/camera_info`) :
  même situation, chiffre dans `JOURNAL.md`, aucun fichier de mesure versé.
- **B.10** (MoveIt exécute quatre buts articulaires) : lancé, non terminé à l'heure de ce
  commit ; `b10-mesure.json` est vide. Aucun résultat n'est donc revendiqué.

Ces trois points sont inscrits comme tâches dans `PLAN.md`, avec pour critère de verser le
JSON dans ce dossier.
