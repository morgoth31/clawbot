# Déploiement 2026-11-23 — C05a : sourcage ROS encadré (manette)

## Tag déployé / précédent

- **À déployer :** `rel-C05a` = `96337a3` (fusion de `fix/REQ-OPS-053-joy-source`)
- **Précédent en production :** `prod-20261122-p13` = `1111bee`
- **Écart :** 11 commits

## Ce que ce déploiement emporte

Rien de C01 à C04 n'avait jamais été déployé. Ce basculement les emporte donc tous :

| Correctif | Contenu déployé |
|---|---|
| C01 | arbre de production figé, arbre de développement séparé (`REQ-OPS-050..052`) |
| C02 | `check.sh` construit depuis zéro, lifte et contrôle ses cliquets (`REQ-TEST-010..013`) |
| C03 | `clawbot-mission-executive` ne dépend plus de `Requires=` sur le serveur de skills (`REQ-EXEC-020..023`) |
| C04 | état des capacités recalculé depuis systemd, `sudoers` régénéré (`REQ-CAPA-010..013`) |
| **C05a** | **`set +u` autour des `source` : `clawbot-joy-teleop` cesse de mourir** (`REQ-OPS-053`) |

## Unités touchées

`services/clawbot-mission-executive.service`, `services/clawbot-skill-server.service`,
`deploy/sudoers/clawbot-capabilities` (+ documentation).

## Construction

47 paquets, mode copie (aucun lien symbolique dans `install/`). `check.sh --build` sur
`rel-C05a` : `Summary: 47 packages finished [3min 8s]`, **conforme**.

## État de référence avant déploiement (`smoke_check.sh`, 00:5x)

**3 échecs, tous antérieurs** : 21 unités avec `NeedDaemonReload` (état hérité de C01),
action `/clawbot/execute_mission` absente, service `/clawbot/mission/decide` absent.
Cadences C12 conformes (`/scan` 10,099 Hz, `/cmd_vel_safe` 19,999 Hz, 1 éditeur).

## Contrôles après déploiement

1. `smoke_check.sh` — les 2 échecs « action/service absents » doivent disparaître avec le
   redémarrage de l'exécutif, et `NeedDaemonReload` avec le `daemon-reload`.
2. `systemctl is-active clawbot-joy-teleop` = `active` **après démarrage**, `journalctl` sans
   `unbound variable`.
3. `/joy` publié en domaine 28 (lecture seule).
4. `systemctl --failed` : aucune unité du robot.
5. `clawbot-mission-executive` reste `active` (C03).

## Résultat (2026-11-23 00:58)

- Sauvegarde : `~/clawbot_backups/20261123-005048` (install.tgz 94 Mo, tag `prod-20261122-p13`).
- `colcon build` dans l'arbre de production : **47 paquets, 2 min 53 s, aucun échec**.
- `daemon-reload` : **plus aucune unité en `NeedDaemonReload`** (21 avant).
- `clawbot-skill-server` puis `clawbot-mission-executive` : `active`, journal « mission_executive pret ».
- `smoke_check.sh` : **conforme, code 0**. Les 3 échecs antérieurs ont disparu ; cadences
  C12 tenues (`/scan` 10,096 Hz, `/cmd_vel_safe` 19,990 Hz, 1 éditeur).
- `clawbot-joy-teleop` : **le défaut de sourcage est corrigé**, `js_joy_source` publie
  `/joy` à **19,1 Hz** (6 axes, 14 boutons). Le téléop refuse ensuite de démarrer :
  `axe 'stick_droit_x' : débattement 0.00 — axe jamais balayé, refaire la calibration`.
  C'est le garde-fou du téléop, pas un défaut de code : la calibration est à refaire par
  l'opérateur.
- **Non installé, volontairement** : `/etc/sudoers.d/clawbot-capabilities` (C04) diffère du
  dépôt. Rien à voir avec la manette, et un sudoers ne s'écrit qu'après `visudo -c`.

Tag de production : **`prod-20261123-c05a`** = `96337a3`.

## Complément 01:07 — calibration de `stick_droit_x`

`clawbot-joy-teleop` refusait ensuite la configuration : `axe 'stick_droit_x' : débattement
0.00 (min 0.0, max 0.0) — axe jamais balayé`. La valeur nulle datait du commit d'origine
`94eb3ba` (2026-11-15) : le fichier n'a jamais été chargeable.

Bornes **mesurées** sur `/joy` (375 messages, 20 s, stick poussé à fond) : axe 2 =
`-1.0000 / +1.0000`, comme les cinq autres axes du même boîtier. Le fichier produit par
l'outil de calibration a été **refusé** : `boutons: {}`, `nb_boutons: 0`, `inverser: true`
sur le stick gauche sans conduite — il aurait supprimé les 13 boutons.

Modification limitée à `min`/`max` de `stick_droit_x`. Commit `bef8455`, tag de production
**`prod-20261123-c05a-calib`**.

Après redémarrage : `✅ ClawbotJoyTeleop prêt — 13 boutons, 6 axes, deadman=-1, mode
initial=bras`. Le téléop démarre **en mode bras** ; le bouton `home` bascule en mode
véhicule ; le bouton `plus` publie un `Twist` nul (arrêt d'urgence du téléop).

## Complément 01:24 — gains gravés, disposition des sticks

| Réglage | Avant | Après | Motif |
|---|---|---|---|
| `linear_scale` | 0,06 m/s | **0,20 m/s** | 0,06 était sous le frottement statique : `/cmd_vel` portait bien ±0,06 mais le robot ne bougeait pas |
| `angular_scale` | 0,25 rad/s | **0,80 rad/s** | trop lent au jugé de l'opérateur |
| stick gauche | rotation | **translation** (avant/arrière + latéral) | demande de l'opérateur |
| stick droit | translation | **rotation** (gauche = trigonométrique) | demande de l'opérateur |

Les gains passent de réglages à chaud à des valeurs gravées dans `joy_teleop_launch.py` :
vérifié après redémarrage de l'unité, sans aucun `ros2 param set`, `linear_scale` = 0,2 et
`angular_scale` = 0,8. Commits `0768076` (gains à chaud), `258d130` (sticks), `d923e64`
(gains gravés). Tag **`prod-20261123-c05a-gains2`**. `smoke_check.sh` : conforme.

## Complément 01:51 — doublon d'unité du lidar, SLAM débloqué

`slam_toolbox` jetait **tous** les scans (`Message Filter dropping message: frame 'laser' …
queue is full`) : le scan était horodaté `laser`, l'arbre TF ne publiait que `laser_link`.

Cause : `clawbot-lidar.service` existait en double. `/etc` pointait sur
`services/clawbot-lidar.service` (33 lignes, **sans** `params_file`) au lieu de
`systemd/clawbot-lidar.service` (17 lignes, avec `config/ydlidar_x3plus.yaml`). Le pilote
tournait donc avec `frame_id: laser` par défaut.

Correctif : suppression du doublon, lien `/etc` repoointé vers `systemd/`, `daemon-reload`,
redémarrages lidar puis slam. Vérifié : `frame_id = laser_link`, `base_link → laser_link`
`[0,105, 0,000, 0,032]`, `/scan` 9,98 Hz, **`map → odom` publié**, `/map` à 0,5 Hz.

Parcours de cartographie (opérateur, manette, mode véhicule) : grille 183×189 à 0,05 m
soit **86,5 m²**, 12 639 cellules connues (36,5 %) — 9 949 libres, 2 690 occupées. Carte
enregistrée dans `/var/lib/clawbot/test_data/carte_slam2d.{pgm,yaml}`.
`smoke_check.sh` : conforme. Commit `26effc9`, REQ-DRV-010.

## Retour arrière

```bash
cd /home/jetson/clawbot
git -c advice.detachedHead=false checkout --detach 1111bee
rm -rf install && tar -C /home/jetson/clawbot -xzf $B/install.tgz
sudo systemctl daemon-reload && sudo systemctl restart clawbot-mission-executive
```

## Indisponibilité estimée

10 à 15 min. **Robot immobile obligatoire** pendant la construction et les redémarrages.
Aucune commande de mouvement n'est envoyée ; la manette ne sera démarrée qu'après les
contrôles, et c'est l'opérateur qui la tiendra.
