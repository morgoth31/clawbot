# État du projet Clawbot — 2027-01-01

**Date** : 2027-01-01, 19 h (Europe/Paris)
**Commit de référence** : `9f6bc79`, branche `feat/carto-prehension` (publiée sur GitHub, non fusionnée dans `main`)
**Commit publié** : `8d50b83` sur `main` (GitHub)
**Robot** : Clawbot X3 Plus, Jetson Orin NX, ROS 2 Humble, domaine 28, `jetson@192.168.1.47`
**Prochaine tâche** : P1-03 — la rotation par goal, avec S1 dans la boucle. Voir [`PLAN.md`](PLAN.md).

Ce document dit ce qui est mesuré, où, et avec quelle preuve. Un chiffre de simulation ne vaut
jamais pour le robot. La version précédente (2026-12-31) est conservée telle quelle dans
[`legacy/ETAT-PROJET-2026-12-31.md`](legacy/ETAT-PROJET-2026-12-31.md), avec un bandeau.

## 1. En trois phrases

Le déplacement simulé est **juste et répétable** : 28 translations dans quatre directions, à
0,30 m comme à 1,00 m, rendent la consigne moins 2,00 cm avec 0,05 mm de dispersion ; les
30 démarrages de la pile sont verts ; la pince bouge ses six articulations.
La **rotation pilotée par un objectif angulaire** fonctionne, **S1 dans la boucle** : six essais,
trois par sens, tous conformes à ±1,9 % (critère ±3 %), sans un seul refus du réflexe.
Sur le **robot**, rien de tout cela n'est démontré : personne ne publie le permis de mouvement,
et le seul chemin de mouvement réel est une dérogation de 120 s.

Deux états coexistent sur le Jetson depuis le 2027-01-01 et il ne faut pas les confondre : les
**fichiers** sont sur `feat/carto-prehension` @ `9f6bc79`, arbre propre et compilé, mais les
**processus en cours** tournent depuis le 2026-12-31 18:04 avec le code de `4bed855`, et n'ont pas
été redémarrés (aucun `daemon-reload`, aucun reboot).

## 2. État par sous-système

| Sous-système | Simulation | Robot réel | Preuve |
|---|---|---|---|
| Démarrage de la pile | **30/30 verts** (monde `piece`, sondes lourdes) | non mesuré | `[P]` `preuves/2027-01-01-sil/demarrages/verdicts.json` |
| Translation 0,30 m | **0,28006 m**, σ 0,05 mm, n = 10 | non mesuré | `[P]` `preuves/2027-01-01-sil/series/ref-01` |
| Translation 1,00 m | **0,98053 m**, n = 3 avec S1 actif (0,98004 m sur 10 essais avant) ; écart constant −2,00 cm (seuil `tolerance_m = 0.02`) | non mesuré | `[P]` `preuves/2027-01-01-rotation/lin-02` |
| Recul / latéral | **0,28093 m** latéral avec S1 actif ; recul −0,28003, gauche +0,28007, droite −0,28017 m (avant S1) | non mesuré | `[P]` `preuves/2027-01-01-rotation/lat-02`, `series/dir-*` |
| Backend factice (sans Gazebo) | 0,98046 m, écart 0,045 % avec le SIL | sans objet | `[P]` `series/factice-01` |
| Rotation à vitesse constante | 0,1 / 0,3 / 1,0 rad/s : **0,00 %** sur la vitesse établie, −1,16 % au plus sur la moyenne | non mesuré | `[P]` `preuves/2027-01-01-rotation/b7b8/` |
| Rotation par goal (`dyaw` ±1,57), S1 actif | **6/6 conformes** : ±1,5505 rad, écart max 1,14°, 0 `invalid_input`, inclinaison 0,45° max | non mesuré | `[P]` `preuves/2027-01-01-rotation/` (`rotG-02`, `rotD-02`) |
| Intrinsèques caméras | fx = **554,383** sur couleur et profondeur, `astra_optical_frame`, 640 × 480 | non mesuré | `[P]` `preuves/2027-01-01-carto/b8-cameras.json` |
| Pince (six articulations, trois poses) | **10 vérifications sur 10**, écart 0,0 rad, six articulations en mouvement à chaque phase | exécute (mesures du 2026-11-11) | `[P]` `preuves/2027-01-01-carto/b9-pince.json` |
| MoveIt planifie et exécute | **4 buts sur 4**, code 1 (`SUCCESS`), écart max 0,00951 rad | non intégré | `[P]` `preuves/2027-01-01-carto/b10-moveit.json` |
| Carte 2D, scan 3D, YOLO + profondeur, saisie | **rapportés** par le banc du plan : 6 × 6 m / 33,6 m², 58 768 points, balle à 6 mm, saisie 4/5 puis 3/3 | non mesuré | `[B]` `plans/2027-01-01-cartographie-prehension.md` — non rejoué ici |
| Permis de mouvement | sans objet | **0 éditeur** de `/safety/reflex_permit`, 1 abonné ; `clawbot-safety-arbitrator` n'est plus connu de systemd (`LoadState=not-found`) | `[M]` `preuves/2027-01-01-sil/robot/releve-lecture-seule.txt` |
| Écriture sur `/cmd_vel_safe` | réflexe seul éditeur, en simulation | **1 éditeur** : le réflexe | `[M]` même relevé |
| Services du robot | — | **14 unités `clawbot*` actives**, toutes démarrées le 2026-12-31 à 18:04 sauf `clawbot-joy-teleop`, qui boucle : son `ExecStart` est `joy_teleop/joy_teleop_wait.sh`, qui attend 120 s le périphérique `/dev/input/js0`, sort en code 1 quand la manette Bluetooth est absente, et repart (`Restart=on-failure`, `RestartSec=5`). `[M]` : `NRestarts=770` le 2027-01-01, `journalctl` montre les deux cycles de 120 s. Il **exécute donc le code de `9f6bc79`** à chaque tour, puisque le wrapper est lu depuis l'arbre de travail, contrairement aux treize autres unités ; `clawbot-arm-controller`, `clawbot-nav2`, `clawbot-move-group`, `clawbot-safety-arbitrator`, `clawbot-arm-guard` inactives | `[M]` `systemctl show` du 2027-01-01 |
| Fichiers sur le robot | — | **`feat/carto-prehension` @ `9f6bc79`**, arbre propre, `commit.env` = `9f6bc79`, compilation 22/22 le 2027-01-01 à 19:31. Sauvegarde : `/home/jetson/sauve-20270101-1927` | `[M]` `git log` et `colcon build` du 2027-01-01 |
| Processus en cours sur le robot | — | **ancien code, `4bed855`** : les processus tournent depuis le 2026-12-31 18:04 et n'ont pas été redémarrés. Aucun `daemon-reload`, aucun reboot. Le nœud de réflexe exécuté n'affiche pas la trace de commit, qui date de `8d50b83` | `[M]` `ps -o lstart` par unité |
| Unités systemd installées | — | **24 des 26 sont des liens** vers `/home/jetson/clawbot/services/*.service`, donc vers l'arbre de travail ; `clawbot-reflexes` et `clawbot-slam` sont `NeedDaemonReload=yes` depuis la bascule. `clawbot-move-group` est une copie et pointe encore `/home/jetson/clawbot-dev` | `[M]` `ls -l /etc/systemd/system` du 2027-01-01 |
| HIL (Jetson dans la boucle) | **inexistant** : `clawbot hil` est un factice local, sans Jetson | — | `[P]` `README.md`, `clawbot:596-598` |
| Tests | **851 tests, 0 échec**, 17 ignorés (833 avant la branche) | non exécutés | `[M]` log de banc `.carto/tests-apres3.log` |

Légende : `[P]` fichier versé dans `docs/preuves/`, `[J]` journal daté + commit sans fichier de
mesure, `[B]` banc séparé rapporté par le plan et non rejoué, `[M]` mesure du 2027-01-01
recopiée dans `preuves/`.

## 3. Ce qui a changé le 2027-01-01

- Campagne SIL complète : séries de translation, 30 démarrages, diagnostic de pince. La
  rotation a échoué **avant** le correctif du châssis `712d3ff` : la cause, établie sur banc
  séparé, est que le châssis descendait 2,8 mm sous les roues et secouait l'IMU simulée (99 %
  des mesures au-delà de 12° à 0,8 rad/s avant, 0 % après). Non rejoué ici.
- Surcouche d'image `clawbot/lab-desktop:humble-carto` : `libignition-sensors6` 6.10.0, donc
  plus besoin du contournement de focale ; `rtabmap-ros` 0.23.13, `depth-image-proc` et
  `explore_lite` présents.
- La pince suit enfin : `mimic_pince` lit `/pince_controller/controller_state` et non plus le
  topic déprécié `~/state`, qui ne remplissait jamais `reference`.
- Une seule source XACRO produit l'URDF et le SDF de Gazebo, avec cinq axes et une pince
  articulée.

## 4. Comment reprendre

1. Lire [`PLAN.md`](PLAN.md) : la prochaine tâche est en tête, une seule.
2. Travailler dans un worktree propre : `git worktree add ../ws-<sujet> -b <branche> feat/carto-prehension`,
   puis `./clawbot test` avant de toucher au code.
3. Mesurer avant de conclure : toute série passe par `./clawbot sil`, qui archive chaque essai.
   Verser le verdict dans `docs/preuves/<date>-<campagne>/` avec la commande qui l'a produit.
4. Ne pas lancer deux SLAM : `slam_toolbox` et `rtabmap` publient tous deux `map → odom`.
   `slam3d/launch/scan3d.launch.py` ne publie **aucune** TF : il lit l'odométrie dans TF et recalé
   le LiDAR. Seul l'ancien `slam3d.launch.py`, remplacé, faisait publier `odom → base` par
   `icp_odometry` en concurrence avec l'EKF.
5. Sur le robot, lecture seule tant que P2-01 (permis de mouvement) n'est pas fait.

## 5. Ce qui n'est pas mesuré, et ne doit pas être cru

- Tout ce qui concerne le **sol réel** : glissement, dérive d'odométrie embarquée, distance
  d'arrêt. Les 0,05 mm de dispersion sont la signature d'un banc déterministe où `/odom`
  recopie la pose Gazebo à 0,1 mm près.
- La **rotation sur le robot** : elle est prouvée en simulation, pas sur le sol réel.
- La **saisie d'un objet** : aucune saisie réelle n'a été refaite depuis le 2026-11-11, et la
  hauteur du sol sous `base_link` n'est pas tranchée (7,6 cm au modèle, 6,4 cm mesurés).
- La **carte 2D et le nuage 3D** de ce dépôt : les chiffres cités viennent d'un autre banc.
- Le **HIL** : n'existe pas.
