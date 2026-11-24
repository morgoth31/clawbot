# Dérive de lacet pendant une rotation, et carte qui pivote par rapport au lidar

Date : 2026-11-24. Branche : `feat/REQ-PERC-017-defloutage-scans` (arbre `/home/jetson/clawbot-dev`).

Ce dossier est écrit pour quelqu'un qui n'a pas suivi la session. Il dit ce qui est mesuré,
ce qui est éliminé et par quelle preuve, et ce qui reste ouvert.

## 1. Problème et critère

Symptôme rapporté par l'opérateur : pendant un tour à la manette, **la carte pivote
progressivement par rapport au lidar** dans RViz ; la carte produite montre des murs
localement dédoublés. Hypothèse de départ de l'opérateur : diamètre de roue.

Critères chiffrés retenus :

| Question | Grandeur | Source |
|---|---|---|
| La dérive existe-t-elle ? | écart rotation lidar / rotation IMU sur un tour complet | recalage global des scans |
| Arrive-t-elle au repos ou en rotation ? | variation de `map→odom` sur 120 s robot immobile | TF |
| Est-elle une échelle ou un biais ? | forme de l'écart (proportionnel à l'angle ou au temps) | courbe de dérive |
| La correction améliore-t-elle la carte ? | cellules occupées isolées, épaisseur des murs | carte `.pgm` |

## 2. La chaîne, ses cadences et ses réglages

Réglages **lus sur les nœuds** (`ros2 param get`), jamais recopiés d'un fichier :

- `/scan` : YDLidar X3 Plus, 10,09 Hz, 2020 rayons, pas angulaire 0,178°,
  `time_increment = 5,005e-05 s`, `scan_time = 0,09897 s`, `invalid_range_is_inf: false`
  donc **les rayons sans retour valent 0,0** (636 rayons sur 2020 sur un scan de repos).
- `slam_toolbox` : `mode=mapping`, `base_frame=base_link`, `odom_frame=odom`,
  `map_frame=map`, `resolution=0.05`, `minimum_travel_distance=0.05`,
  `minimum_travel_heading=0.05`, `minimum_time_interval=0.1`, `map_update_interval=2.0`,
  `correlation_search_space_dimension=0.8`, `min/max_laser_range=0.15/8.0`.
  Ces valeurs sont passées **en ligne de commande par l'unité** : `config/slam_toolbox_mapping.yaml`
  n'est donc pas lu par le nœud en service.
- TF : `base_link ← laser_link` = `[0.105, 0, 0.032]`, sans rotation. `map ← odom` porte la
  correction du SLAM.
- EKF (`config/ekf.yaml`) : `odom0_config` index 11 (vyaw) à `false`, `imu0_config` index 11 à
  `true` → **le cap d'odom vient du gyroscope, jamais des roues**. La TF `base_link → imu_link`
  vaut RPY(−180°, 0, −90°) : le `gz` brut du MCU est de signe opposé au lacet base. C'est le
  montage, pas un défaut — l'EKF applique la rotation du TF.
- Téléop : `angular_scale = 0,8 rad/s` (défaut du code : 1,5), `linear_scale = 0,2 m/s`
  (défaut : 0,5), `deadman_button = -1`. L'arbitre ne borne pas la vitesse : il arbitre les
  sources et les conditions de sûreté.
- Commande maximale observée sur `/cmd_vel_safe` : 0,798 rad/s ; réalisée : roues 0,362,
  IMU 0,359 → **rapport réalisé/commandé = 0,96**.

## 3. Mesures

### 3.1 Rotation totale sur un tour de manette (1096 scans, 108,3 s)

Recalage global du dernier scan sur le premier, translation libre, 89,4 % des points sous
10 cm, résidu moyen 44 mm. L'ICP converge vers 19,17° depuis **n'importe quel départ entre
15° et 27°** : minimum unique et large.

| Source | Rotation mesurée | Écart au lidar |
|---|---|---|
| lidar (référence) | 379,17° | — |
| roues `/odom_raw` | 380,5° | +0,35 % |
| IMU intégrée (EKF) | 382,4° | **+0,85 %** |
| pose `/odom` | 382,4° | +0,85 % |

Correction appliquée par le SLAM entre `map` et `odom` pendant ce tour : **+5,4°**, appliquée
progressivement. C'est exactement le pivot observé dans RViz.

### 3.2 Au repos

120 s robot immobile, relevés toutes les 10 s : `map→odom` est resté **figé à +5,40°**
(variation 0,00°). Gyroscope : moyenne +0,000112 rad/s = **0,0064 °/s**, intégrale errante
entre 0,0° et +1,0° sur 130 s (bruit basse fréquence, pas un biais constant).
Conclusion : **aucune dérive au repos** ; la dérive apparaît en rotation et croît avec
l'angle parcouru → erreur d'échelle, pas biais.

### 3.3 Part non rigide d'un scan (ce que le défloutage peut corriger)

Résidu d'appariement de deux scans consécutifs après recalage rigide — donc exactement la
distorsion interne :

| Régime | RMS | moyen | médian | \|ω\| |
|---|---|---|---|---|
| repos | 8,4 mm | 3,6 mm | 1,5 mm | 0,003 rad/s |
| rotation 0,20–0,45 rad/s | 13,4 mm | 7,0 mm | 2,9 mm | 0,149 rad/s |
| rotation > 0,45 rad/s | 24,6 mm | 12,9 mm | 6,3 mm | 0,577 rad/s |

### 3.4 Carte produite pendant le tour (nœud SLAM redémarré, sain)

169 × 87 cellules = 8,45 × 4,35 m ; 38,8 % connues ; 482 occupées ; 5223 libres ;
**18 cellules occupées isolées (3,7 % des occupées)**. Contrôle visuel : murs localement
épais et dédoublés, coins mal recouverts, deux bras blancs suggérant un dédoublement
angulaire.

## 4. Hypothèses éliminées, avec leur preuve

| Hypothèse | Preuve d'élimination |
|---|---|
| **Diamètre de roue faux** (hypothèse de l'opérateur) | réalisé/commandé = 0,96 ; roues vs lidar = +0,35 %, soit l'écart le plus faible des trois sources. Un diamètre faux décalerait les roues contre l'IMU **et** contre le lidar : ce n'est pas observé. Corriger le diamètre introduirait l'erreur cherchée. |
| Biais gyroscopique au repos | `map→odom` constant sur 120 s ; gyro 0,0064 °/s errant. La dérive est proportionnelle à l'angle, pas au temps. |
| Nœud SLAM figé comme cause unique | Le nœud en service depuis 21:02 publiait une carte gelée à 595 cellules connues pendant 3 h 49 (journal : services actifs, `map_update_interval` 2 s respecté mais contenu identique). Après redémarrage à 00:50, la carte d'une pose unique est propre et sans dédoublement. Ce défaut était réel et aggravant, mais le pivot subsiste sur un nœud sain : il n'explique pas tout. |
| « Flou intra-scan de 87 mm » (mesure intermédiaire de la session) | **Artéfact.** Mesuré dans une fenêtre angulaire fixe de 14° qui, le robot tournant, ne regardait plus le même mur mais une porte ou un coin. La vraie part non rigide est de 7 mm (§3.3). Toute conclusion bâtie sur les 87 mm était fausse. |
| Estimateur incrémental de lacet (332,7°, soit −47°) | Faux, et invalidé par deux voies : son autotest dans le régime réel (150 pas de 0,025 rad → −0,02 %) et le recalage global (§3.1). La perte venait des scans en rotation rapide, pas de l'IMU. |

## 5. Hypothèses ouvertes

| # | Hypothèse | Mesure qui tranche |
|---|---|---|
| H1 | Échelle du gyroscope surestimée de ~0,85 % | A/B carte avec facteur 0,9916 appliqué au taux de lacet publié : si les cellules isolées et l'épaisseur des murs baissent, H1 tient. |
| H2 | Échelle angulaire du **lidar** sous-estimée de ~0,8 % | Le même A/B : si la carte empire, c'est le lidar qui a raison et le facteur doit être retiré. Calibration directe impossible ici : les murs exploitables ne font que 11° et le résidu de rectitude reste à 232 mm quel que soit le facteur. |
| H3 | La distorsion intra-scan (7 à 13 mm) entretient la dérive d'appariement | Défloutage (REQ-PERC-017) puis A/B carte sur deux tours identiques. |

H1 et H2 ne peuvent pas être départagées sans une rotation d'angle connu par construction :
sur 90° une erreur de 0,85 % vaut 0,77°, en dessous de la précision d'un geste à la main.
Le critère qui reste valable est l'artefact : quelle carte est la plus propre.

## 6. Artefacts

Tous dans `/home/jetson/debug-artifacts/2026-11-24-derive-rotation/` (hors dépôt, hors `/tmp`) :

| Fichier | md5 | Contenu |
|---|---|---|
| `tour_lidar.npz` | `014b578a20690b46acbba19f705b63de` | 1096 scans + /odom + /odom_raw + imu + /cmd_vel_safe du tour |
| `carte_courante.pgm` | `16b4498496db0a9c9370d1491b1290c1` | carte produite pendant le tour (§3.4) |
| `moniteur.csv` | `1fce038d1249fcb4d85f4f074352240e` | lacet cumulé et couverture, premier tour (nœud malade) |
| `derive.txt` | `0eb7927e2e277f8c068c1cf2557b8628` | courbe de dérive lidar/IMU par instant |
| `biais.log` | `c6837ed9168d0bc3ef57748f1f024ff6` | `map→odom` et gyro au repos, 130 s |
| `outils/*.py` | — | instruments de la session (voir §7) |

## 7. Reproduction

```bash
cd /home/jetson/debug-artifacts/2026-11-24-derive-rotation/outils
unset VIRTUAL_ENV PYTHONPATH; source /opt/ros/humble/setup.bash
/usr/bin/python3 analyser_tour.py ../tour_lidar.npz          # lidar vs IMU vs roues
/usr/bin/python3 valider_instrument.py 0.025 150 0.002        # valide l'instrument
/usr/bin/python3 icp_global.py ../tour_lidar.npz             # recalage global, translation libre
/usr/bin/python3 finesse_recalage.py ../tour_lidar.npz       # largeur du minimum
/usr/bin/python3 part_non_rigide.py ../tour_lidar.npz        # distorsion intra-scan
/usr/bin/python3 rotation_globale.py ../tour_lidar.npz       # rotation totale sans accumulation
```

Enregistrer un nouveau tour (lecture seule sur le domaine, ne publie rien) :

```bash
ROS_DOMAIN_ID=28 python3 enregistrer_tour.py --duree 300 --out tour.npz
```

## 8. Pièges rencontrés, à ne pas repayer

1. **Une fenêtre angulaire fixe ne mesure pas la distorsion** : le robot tourne, la fenêtre
   change de décor. C'est ce qui a produit le faux chiffre de 87 mm.
2. **La couture d'un lidar 360° tombe dans son secteur mort** : les rayons 0 et N−1 valent 0,0,
   la mesure de continuité ne rend rien.
3. **`Twist` n'a pas d'en-tête** : horodater à la réception, sinon `AttributeError` en plein vol.
4. **Un recalage à rotation seule est biaisé par la translation** : refaire la recherche avec
   translation libre a déplacé le résultat de 332,7° à 379,17°.
5. **Valider l'instrument dans le régime réel**, pas seulement sur deux gros sauts : 150 pas de
   0,025 rad donnent −0,02 % d'erreur, alors que 1 095 pas accumulés en rotation rapide
   perdaient 12 % — la différence venait du signal, pas de l'algorithme.
6. **Aucun bag de référence n'existe sur ce poste** (`/var/lib/clawbot/test_data` absent) :
   d'où un enregistreur `.npz` maison.
7. `terminal` refuse une commande contenant `&` dans un heredoc : écrire un fichier de script.
8. `scripts/check.sh` refuse `ROS_DOMAIN_ID=28` ; il faut `unset ROS_DOMAIN_ID`.

## 9. État de la session à la reprise

- Branche `feat/REQ-PERC-017-defloutage-scans` créée depuis `main` (la production
  `prod-20261123-c05a-rel` y est contenue).
- `requirements/PERC.yaml` : REQ-PERC-017 (défloutage, `level: unit`) et REQ-PERC-018
  (carte, `level: hardware`, `status: draft`) ajoutées. **Aucun code écrit.**
- `clawbot-slam` redémarré à 00:50 (l'ancien nœud était figé depuis 21:02) : la carte en
  mémoire est celle du §3.4, non sauvegardée.
- `clawbot-joy-teleop.service` : activé et démarré (il ne l'était pas — aucun démarrage au
  boot, seule la présence du fichier d'unité était « linked »).
- Décision attendue de l'opérateur : facteur d'échelle gyroscopique 0,9916 (H1) validé par
  A/B carte, puis défloutage, puis garde-fou « carte figée » dans `clawbot_health`.
