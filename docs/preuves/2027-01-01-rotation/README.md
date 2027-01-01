# Preuves — rotation et translation avec S1 dans la boucle, 2027-01-01

Banc de simulation, conteneur `clawbot/lab-desktop:humble-carto`, ROS 2 Humble,
Gazebo Fortress, domaine 30, `ROS_LOCALHOST_ONLY=1`. **Aucun accès au robot.**
Commit de toutes les séries : **`9f6bc79`** (`feat/carto-prehension`). Un seul
serveur Gazebo à la fois, seuils et image figés, aucune série relancée pour
améliorer un chiffre.

## Ce que ces séries prouvent

La rotation par objectif angulaire **fonctionne avec S1 actif**, dans les deux sens,
et le réflexe ne refuse plus rien : sur les 12 essais, **zéro `invalid_input`** et
**zéro alerte `kInclinaison`** (bit 4). L'essai `dir-tourneG-01`, qui avait échoué,
avait tourné sur `1fb226a`, **avant** le correctif de châssis `712d3ff`.

| Série | Consigne | Bornes | n | Conformes | Moyenne | Écart max |
|---|---|---|---|---|---|---|
| `rotG-02` | +1,57 rad | 1,5177 – 1,6223 | 3 | 3 | +1,55047 rad (88,83°) | −1,14° |
| `rotD-02` | −1,57 rad | −1,6223 – −1,5177 | 3 | 3 | −1,55047 rad (−88,83°) | +1,14° |
| `lin-02` | 1,00 m | 0,95 – 1,05 | 3 | 3 | 0,98053 m | −0,0200 m |
| `lat-02` | 0,30 m latéral | 0,27 – 0,33 | 3 | 3 | 0,28093 m | −0,0197 m |

Verdict du juge (`verifier_serie.py`, un bilan par série) : **4 séries sur 4
conformes, 12 essais sur 12**. Synthèse : `bilan-campagne.json`.

## Ce que le réflexe a vu pendant ces essais

Pour chaque essai, `imu_reflex.json` porte l'inclinaison relue sur `/imu/data_raw`
avec la matrice `imu_vers_base` du modèle généré (celle que le nœud de réflexes
utilise) et le décompte de ses décisions :

    inclinaison maximale observée        0,45°   (seuil du réflexe : 12°)
    décisions allowed                    64 à 112 par essai
    décisions invalid_input              0
    alertes kInclinaison (bit 4)         0

C'est exactement ce que la campagne précédente ne pouvait pas montrer : elle
comptait 494 `allowed` contre 512 `invalid_input`, tous porteurs du bit 4.

## Les biais mesurés, et ce qu'ils sont

- **Rotation : −1,1° environ** sur 90°, soit −1,25 %. Reproductible sur les six
  essais, dans les deux sens, et dans les bornes de ±3°.
- **Translation et latéral : −2,0 cm environ**, soit −1 à −2 %. C'est le même
  déficit additif constant que les séries précédentes, dû à l'arrêt de la boucle à
  `tolerance_m = 0.02`.
- **Facteur temps réel 0,89 à 0,95** : toute moyenne calculée sur le temps mural
  fabriquerait un faux déficit de 10 %. Les moyennes de ce dossier sont calculées
  sur l'horodatage des messages d'odométrie.

## B.7 et B.8 refaits, pour conserver les fichiers

`b7b8/mesure-observation.json` (réflexe en observation, S1 pilote) et
`b7b8/mesure-pilote.json` (réflexe actif) : vitesse établie **exactement** la
consigne aux trois valeurs 0,1 / 0,3 / 1,0 rad/s (écart 0,0 %), moyenne −1,0 à
−1,16 % en temps simulation, et les deux caméras avec `fx = fy = 554,383`,
`cx = 320`, `cy = 240`, `frame_id = astra_optical_frame`, 640 × 480.

## Trois exécutions avortées, qui ne sont pas des mesures

Archivées avec leur note, et à ne pas compter comme essais :

1. `rotG-02/essai-01` première exécution : l'enregistreur IMU/réflexe s'est planté au
   démarrage (`NameError: rclpy`), aucune donnée produite.
2. `rotG-02/essai-01` deuxième exécution et `rotG-02/essai-03` première exécution :
   le PBIT a été demandé avant la première réception du scan par l'arbitre,
   `complete_pbit(passed=False)` a latché `FAULT_LATCHED`, et les nouvelles
   tentatives ne lèvent pas ce verrou (`safety_core.py:106-110`). Signature :
   code de sortie 12, à l'étape de préparation, motif « `/safety/complete_pbit`
   refusé ou muet ».
3. La première passe de B.7 est tombée dans le même piège.

Cause : mon harnais armait environ 5 s après le lancement alors que la séquence
validée attend que les capteurs soient prêts. Correction apportée au harnais, pas
au robot : attente réelle de `/odom`, `/scan` (360/360), `/voltage` et
`/safety/state` avant le PBIT. Aucun seuil ni tolérance touché.

## Reproduire

    ros2 launch clawbot_sim sim.launch.py backend:=sim headless:=true monde:=piece.sdf \
        jeton_operateur=/tmp/clawbot_sim_jeton pose_initiale:=transport
    python3 clawbot_sim/scripts/preparer_transport_sim.py --armer-base
    # puis la consigne, et la mesure sur /odom

L'archive complète (journaux de lancement, `sim.log`, poses, commandes) est sur la
station dans `.carto/rot/<série>/`, non versionnée.
