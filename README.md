# Clawbot X3 Plus — robot mobile, code et documents

Robot mobile à roues mecanum (châssis Yahboom X3 Plus, Jetson Orin NX, ROS 2 Humble), bras
6 servos et pince articulée, LiDAR TG30, caméra de profondeur Astra Pro+, caméra au poignet.
Le but du projet est que l'agent **Hermes** s'en serve : explorer et cartographier une pièce,
reconnaître un objet, s'en approcher et le saisir, en gardant des protections qui ne dépendent
pas du logiciel de haut niveau.

Ce dépôt contient le code embarqué, l'outillage de simulation et la documentation. Il ne
contient pas de photo du robot réel ; les seules images sont des captures d'écran de Gazebo
et de RViz ([`docs/captures/`](docs/captures/README.md)).

## Où en est le projet

| Élément | Valeur |
|---|---|
| Branche publiée | `main`, dernier commit publié `8d50b83` |
| Branche de travail courante | `feat/carto-prehension` (tip `11afc64`), non fusionnée : cartographie 2D/3D, perception, bras |
| Documentation de l'état | [`docs/ETAT-PROJET.md`](docs/ETAT-PROJET.md) — daté, avec les preuves |
| Plan de développement | [`docs/PLAN.md`](docs/PLAN.md) — la seule liste de tâches, avec la prochaine |
| Spécification (but, architecture) | [`CLAWBOT_SPEC_V3.md`](CLAWBOT_SPEC_V3.md) |
| Preuves | [`docs/preuves/`](docs/preuves/2027-01-01-sil/README.md) |
| Version déployée sur le robot | `4bed855`, HEAD détaché, arbre modifié (voir ETAT-PROJET) |

## Architecture

```mermaid
flowchart LR
  H["Hermes<br/>agent LLM"] -->|MCP| MCP["serveur MCP<br/>clawbot_mcp"]
  MCP --> SK["exécutif<br/>skill_server"]
  SK -->|"/cmd_vel/skill"| S1["S1<br/>réflexes C++"]
  S1 -->|"/cmd_vel_safe"| DRV["pilote base<br/>ros2-driver-node"]
  DRV --> W["roues"]
  LID["LiDAR TG30"] --> S1
  LID --> SLAM["SLAM<br/>slam_toolbox"]
  SLAM --> NAV["Nav2"]
  NAV -->|"/cmd_vel/nav"| S1
  CAM["Astra / caméra poignet"] --> PER["perception<br/>YOLO + profondeur"]
  PER --> SK
  ARM["bras + pince<br/>ros2_control"] --- SK
  S1 -.->|"même code,<br/>backend différent"| GZ["Gazebo Fortress<br/>simulation"]
```

Le même graphe tourne en simulation et sur le robot. Ce qui change est le **backend** :
Gazebo, capteurs factices, ou pilotes matériels. `S1` est l'autorité de sûreté : rien ne
bouge sans son accord, et il est le seul à écrire `/cmd_vel_safe`.

## Ce qui marche, et où

Deux colonnes, jamais mélangées : ce qui est **mesuré en simulation** et ce qui est
**mesuré sur le robot**. Un chiffre de simulation ne dit rien du robot.

| Fonction | Simulation | Robot réel |
|---|---|---|
| Déplacement 0,30 m | **mesuré** : 0,28006 m, σ 0,05 mm, n = 10 | non mesuré |
| Déplacement 1,00 m | **mesuré** : 0,98004 m, n = 10 (même écart de −2,00 cm) | non mesuré |
| Recul / gauche / droite 0,30 m | **mesuré** : −0,28003 / +0,28007 / −0,28017 m, n = 3 chacun | non mesuré |
| Backend factice (sans Gazebo) | **mesuré** : 0,98046 m, écart 0,045 % avec le SIL | sans objet |
| Rotation à vitesse constante (0,1 / 0,3 / 1,0 rad/s) | **mesuré** : 0,00 % sur la vitesse établie, −1,63 % au plus sur la moyenne (critère ±5 %) | non mesuré |
| Rotation par goal (`dyaw` 1,57 rad) | **échoue** : 1,1992 rad rendus, `NO_PROGRESS` ; avec S1 armé : 0 rad | non mesuré |
| Démarrage de la pile | **mesuré** : 30/30 verts | non mesuré |
| Intrinsèques caméras (fx) | **mesuré** : 554,383 sur les deux `camera_info` | non mesuré |
| Carte 2D autonome, scan 3D, YOLO + profondeur, MoveIt, saisie | **rapporté** par le plan (`plan-cartographie-prehension.md`), non rejoué ici | non mesuré |
| Mouvement autonome | oui, en simulation | **non** : personne ne publie le permis de mouvement, seule une dérogation de 120 s l'autorise |
| Bras et pince | **remesuré** : six articulations, trois poses du bras, 10 vérifications sur 10 ; MoveIt exécute 4 buts sur 4 | exécute (mesures du 2026-11-11) |
| HIL (Jetson dans la boucle) | — | **inexistant** |

Détail, dates, commits et commandes : [`docs/ETAT-PROJET.md`](docs/ETAT-PROJET.md) et
[`docs/preuves/2027-01-01-sil/`](docs/preuves/2027-01-01-sil/README.md).

## Commandes

Une seule commande, `./clawbot` (à la racine du dépôt, sur la station d'essai) :

| Commande | Ce qu'elle fait | Gazebo |
|---|---|---|
| `./clawbot sim [--rviz] [--gui]` | pile complète en simulation | oui |
| `./clawbot sil [--dx m] [--dy m] [--dyaw rad] [--sans-reflexe]` | scénario SIL mesuré, essai archivé | oui |
| `./clawbot hil [--dx m] [--dy m] [--dyaw rad]` | **mode factice** : nœuds réels, base et capteurs simulés, **aucun Jetson, pas de Gazebo** | non |
| `./clawbot nav [--distance m]` | SLAM + Nav2 dans la pièce, retour au départ mesuré | oui |
| `./clawbot pince` | dix saisies de cube par le bras simulé | oui |
| `./clawbot profondeur` | trois distances mesurées par la caméra de profondeur | oui |
| `./clawbot mission` / `demo` | scénario de bout en bout, piloté par tâches | oui |
| `./clawbot rviz sim\|robot` | RViz seul | selon le mode |
| `./clawbot test [paquet]` | compile et teste dans un conteneur sans réseau ni matériel | non |
| `./clawbot robot`, `./clawbot deploy` | **non implémentés** (sortie 3) | — |

`clawbot hil` **n'est pas du HIL** : c'est un banc factice local, sans Jetson. Le nom est
trompeur et sera corrigé ; le HIL véritable est l'étape 2 du plan.

## Documents

- [`docs/PLAN.md`](docs/PLAN.md) — plan unique, prochaine tâche, décisions attendues, défauts ouverts.
- [`docs/ETAT-PROJET.md`](docs/ETAT-PROJET.md) — état du jour, par sous-système, avec les preuves.
- [`CLAWBOT_SPEC_V3.md`](CLAWBOT_SPEC_V3.md) — but, architecture, ce qui disparaît, le dépôt.
- [`AGENTS.md`](AGENTS.md) — comment travailler dans ce dépôt (droits, étapes, comptes rendus).
- [`JOURNAL.md`](JOURNAL.md) — journal daté, non réécrit : chaque entrée dit fait, preuve, commit, reste.
- [`docs/preuves/`](docs/preuves/2027-01-01-sil/README.md) — résumés de campagne, avec la commande qui les a produits.
- [`docs/index.md`](docs/index.md) — documentation historique du matériel et de l'exploitation.

## Site de documentation

```bash
mkdocs serve -a 0.0.0.0:8080     # http://localhost:8080
mkdocs build --strict
python3 generate_docs.py        # régénère la référence API
```
