# Campagne SIL 2027-01-01 — du démarrage fiable au déplacement qualifié

Rapport de campagne. Branche `campagne/sil-2027-01-01`, image
`clawbot/lab-desktop:humble-urdf`, banc local (RTX 4060 Ti, rendu EGL headless),
commit au départ de la campagne `1fb226a`, journal `17b9a9f` puis ce rapport.

Aucun seuil, gain, limite ni tolérance n'a été modifié pendant la campagne. Aucune série
n'a été relancée. Aucun mouvement ni déploiement sur le robot.

---

## 1. Ce qui est démontré, en une phrase

Le déplacement simulé est **juste et répétable** : sur 28 essais de translation, la
distance rendue vaut la consigne moins 2,00 cm avec une dispersion de 0,05 mm, dans les
quatre directions et sur les deux axes, et le même résultat est obtenu à 0,30 m comme à
1,00 m, en SIL comme en factice. La **rotation, elle, échoue** : le réflexe coupe la
consigne de lacet un cycle sur deux.

---

## 2. Tableau des étapes

| étape | essais | conformes | non conformes | indéterminés | critère |
|---|---|---|---|---|---|
| 0 préparer et figer | — | — | — | — | atteint (`.campagne/contexte-153636/contexte.json`) |
| 1 supprimer getenv/setenv | instrumenté, non compté | — | — | — | atteint (preuve LD_PRELOAD) |
| 2 prouver le correctif du plugin | 30 démarrages | 30 | 0 | 0 | atteint, 3 avertissements rattrapés |
| 3 rendre `clawbot sil` exploitable | `blanc-01` 1 essai | 1 | 0 | 0 | atteint |
| 4 série de référence 0,30 m | 10 | 10 | 0 | 0 | atteint |
| 5.1 précision 1,00 m | 10 | 10 | 0 | 0 | atteint |
| 5.2 recul −0,30 m | 3 | 3 | 0 | 0 | atteint |
| 5.2 gauche +0,30 m | 3 | 3 | 0 | 0 | atteint |
| 5.2 droite −0,30 m | 3 | 3 | 0 | 0 | atteint |
| 5.3 rotation +1,57 rad | 1 + 2 non lancés | 0 | 1 | 2 | **NON atteint** |
| 5.3 rotation −1,57 rad | 0 | — | — | 3 | **non lancée** (arrêt au premier échec) |
| 6 comparaison factice | 5 | 5 | 0 | 0 | atteint, écart 0,045 % |
| 7 robot, lecture seule | — | — | — | — | relevé fait, **défaut trouvé** |
| 8 non-régression | 30 démarrages | 30 | 0 | 0 | atteint |
| 8 pince | 2 essais de diagnostic | 0 | 2 | 0 | **cause établie**, non corrigée |

---

## 3. Statistiques des séries vertes

| série | consigne | n | moyenne | écart-type | min | max | /scan (Hz) | rtf | durée (s) |
|---|---|---|---|---|---|---|---|---|---|
| `ref-01` | 0,30 m | 10 | 0,28006 m | 0,00005 m | 0,2800 | 0,2801 | 8,97 (8,67–9,06) | 0,897 | 27 (25–30) |
| `prec-01` | 1,00 m | 10 | 0,98004 m | 0,00005 m | 0,9800 | 0,9801 | 9,04 (8,95–9,11) | 0,904 | 36 (33–38) |
| `dir-recul-01` | −0,30 m | 3 | −0,28003 m | 0,00006 m | −0,2801 | −0,2800 | 9,02 (8,96–9,08) | 0,903 | 27 (26–28) |
| `dir-gauche-01` | +0,30 m | 3 | +0,28007 m | 0,00006 m | +0,2800 | +0,2801 | 9,04 (8,97–9,13) | 0,905 | 26 (25–28) |
| `dir-droite-01` | −0,30 m | 3 | −0,28017 m | 0,00015 m | −0,2803 | −0,2800 | 9,08 (9,05–9,11) | 0,909 | 25 (24–28) |
| `factice-01` | 1,00 m | 5 | 0,98046 m | 0,00023 m | 0,9801 | 0,9807 | 10,00 (10,00–10,00) | 1,000 | 13 (12–15) |

Le déplacement latéral résiduel d'un pas avant est de 0,0000 m ; la rotation résiduelle
d'un pas latéral est de −0,092°.

### Le déficit de 2 cm est additif, et c'est une décision du code, pas une erreur

À 0,30 m comme à 1,00 m, l'écart vaut −2,00 cm, avec la même dispersion. Il ne suit donc
pas la distance : c'est l'arrêt de la boucle à `tolerance_m = 0.02`. Le déplacement est
juste à 2 cm près **parce que la boucle décide de s'arrêter là**. Le corriger demande de
changer ce seuil — hors du périmètre de cette campagne.

### Ce que la répétabilité mesure, et ce qu'elle ne mesure pas

L'écart-type de 0,05 mm est la signature d'un **banc déterministe** : la pose vient d'un
contrôleur cinématique sans aléa, et `/odom` est la recopie de la pose Gazebo
(`OdometryPublisher` lit la pose par l'ECM, écart mesuré 0,1 mm). Leur accord ne prouve donc
pas l'indépendance des deux sources. Cette répétabilité n'est **pas** celle d'un sol réel.

---

## 4. Toutes les séries, y compris celles qui ont échoué

### `dir-tourneG-01` — rotation, NON CONFORME, archive `.campagne/dir-tourneG-01`

- essai-01 : goal accepté, `outcome=1`, `error_code=NO_PROGRESS`, message « blocage : aucune
  rotation mesurée ». Rotation rendue **1,1992 rad** pour 1,57 commandé, soit **−21,25°**
  (−23,6 %), en 40 s, 404 échantillons d'odométrie, scan 8,97 Hz, rtf 0,897.
- essai-02 et essai-03 : INDÉTERMINÉS (non lancés, arrêt au premier échec).
- Cause mesurée : sur les 1008 cycles de décision du réflexe, **494 `allowed`** (wz = 0,8)
  et **512 `invalid_input`** (wz forcé à 0), tous porteurs de `alertes = 4`, soit le bit
  `kInclinaison` (base jugée inclinée de plus de 12°). Vitesse de rotation effective
  ≈ 0,03 rad/s au lieu de 0,8.
- La même alternance existe dans **tous** les essais, y compris les 28 translations qui ont
  réussi : la translation la tolère (sa boucle attend d'arriver), la rotation non (son
  garde-fou de progression abandonne).
- Ce qui a été écarté : la matrice `imu_vers_base` calculée depuis l'URDF généré a pour
  troisième ligne `(−0,0001 ; 0 ; −1)` et, avec l'accélération mesurée `az = −9,81`
  (500 échantillons, un seul éditeur sur `/imu/data_raw`), l'inclinaison vaut **0,0°** :
  elle est correcte. L'inversion essayée a bloqué 86 cycles sur 86 ; elle a été annulée.
- **Point ouvert** : l'alerte tombe alors que l'inclinaison mesurée est nulle. Il faut une
  trace dans le nœud (inclinaison, alertes, âges, un enregistrement par cycle) pour trancher
  entre un signe qui bascule par instants et un autre chemin de garde.
- Mesure à instruire : `rear_m` vaut **0,0 m** dans tous les cycles, même quand 2,8 m sont
  libres derrière. Sans effet sur ce blocage (`rotation_libre` reste vrai), mais faux.

### `dir-tourneD-01` — rotation, NON LANCÉE

Arrêt au premier échec de la série précédente, comme demandé. Aucun essai, aucun résultat.

### Pince `/pince_controller/follow_joint_trajectory échec 6/-4` — 7 essais sur 10 en `./clawbot sil`

- Diagnostic établi sur 2 essais archivés (`.campagne/pince-diag-01`, `pince-diag-02`,
  note `DIAGNOSTIC_PINCE.md`).
- Chaîne mesurée : `mimic_pince.py:35` lit `ETAT_PINCE = "/pince_controller/state"`, topic
  **déprécié** dont le champ `reference` n'est jamais rempli (0 message sur 1673), alors que
  `/pince_controller/controller_state` l'est (1678 sur 1678). Conséquence : aucune consigne
  n'est publiée sur `/doigts_controller/commands` (0 message), les cinq doigts restent à 0,
  ils bloquent mécaniquement le doigt moteur, `grip_joint` ne bouge pas, l'écart atteint la
  tolérance de trajectoire (0,050392 rad contre 0,050000) et le contrôleur abandonne.
- Ce n'est donc **ni** une consigne inatteignable (la consigne −0,265222 rad est dans les
  limites [−1,54 ; 0]) **ni** un problème de tolérance (elle est déclarée à 0,005 rad pour le
  goal et 0,05 pour la trajectoire ; une tolérance à 0 désactiverait le contrôle dans
  Humble). L'abandon est une détection correcte d'un suivi réellement rompu.
- Correction identifiée, **hors périmètre** : faire suivre à `mimic_pince` le topic
  `controller_state`, qui porte la référence.
- Le couple n'est pas mesurable : aucune interface d'effort n'est déclarée pour la pince,
  `/joint_states.effort` reste à 0.

---

## 5. Robot, en lecture seule (aucune publication, aucun redémarrage)

Relevé `ROS_DOMAIN_ID=28`, `jetson@192.168.1.47` :

| topic | éditeurs | abonnés |
|---|---|---|
| `/safety/reflex_permit` | **0** | 1 (`reflex_translation`) |
| `/safety/state` | **0** | 3 (`director`, `health_monitor`, `skill_server`) |
| `/cmd_vel_safe` | 1 (`reflex_translation`) | 3 (`driver_node`, `capability_manager`, `health_monitor`) |

`clawbot-reflexes` : active. `clawbot-safety-arbitrator` : **inactive**.

1. **Qui publie le permis et l'état ?** Personne. Le nœud qui devait le faire
   (`clawbot-safety-arbitrator`) est arrêté.
2. **Le réflexe peut-il avoir un permis valide sans dérogation ?** Non. Il n'accepte une
   consigne que si le permis a moins de `permis_timeout_s` = 0,25 s, sinon seule une
   dérogation l'assume. Sans éditeur du permis, la seule voie de mouvement sur le robot est
   aujourd'hui la dérogation — exactement ce que la marche normale doit interdire.
3. **Proposition pour la V3** : un seul nœud pour l'armement, l'état et le permis, actif au
   démarrage ; permis publié à 20 Hz pour une expiration de 0,25 s (la valeur que le réflexe
   attend déjà) ; le réflexe reste le seul éditeur de `/cmd_vel_safe` — c'est mesuré, il
   l'est ; arrêt si ce nœud meurt — déjà couvert côté moteurs par `base_driver.py:384`, qui
   coupe après `cmd_timeout_s` = 0,3 s sans consigne non nulle ; réarmement explicite par
   l'opérateur ; aucune utilisation de la dérogation en mode normal.

---

## 6. Prouvé / non prouvé / point ouvert

**Prouvé par cette campagne**

- Le plantage `getenv`/`setenv` a une cause identifiée (thread de découverte de
  ignition-transport lisant `environ` pendant que `addResourcePaths` le réalloue) et un
  correctif dont l'effet est mesuré : après correctif, `SDF_PATH`, `IGN_FILE_PATH` et
  `IGN_GAZEBO_RESOURCE_PATH` sont **remplacés** et non plus **ajoutés** après le démarrage du
  fil de découverte.
- Le correctif du plugin (`f.wait_for(2s)`) est exercé : 3 avertissements « nouvelle demande »
  sur 30 démarrages, tous rattrapés, 30/30 verts.
- Le déplacement simulé est juste et répétable, dans les deux sens et sur les deux axes, en
  SIL et en factice.
- Les essais sont archivés et relisibles après l'arrêt du conteneur (commande, `sim.log`,
  JSON du scénario et des mesures, poses avant/après, sécurité, éditeurs de `/cmd_vel_safe`).

**Non prouvé**

- La suppression définitive du segfault : le correctif est prouvé par instrumentation, pas par
  non-réapparition (taux réel inconnu, 41 lancements sans plantage avant correctif).
- La rotation : elle échoue, cause partiellement établie (voir §4).
- Le facteur 2,04 observé plus tôt : artefact de projection, jamais confirmé au sol.

**Non prouvé par cette campagne — à ne pas confondre avec un échec**

Sol réel, glissement, odométrie embarquée du Jetson, mouvement du bras et de la pince en
conditions réelles, HIL sur Jetson, permis de rouler sur le robot. Tout ce qui précède est
mesuré en simulation ou sur banc factice ; le backend nommé `hil` des essais factice est un
**factice local**, sans Jetson.

---

## 7. Reste à faire, par ordre

1. Instrumenter le nœud de réflexes pour nommer la garde qui tombe pendant la rotation
   (ajout de journal inerte, aucun seuil touché), puis reprendre `dir-tourneG-01` et
   `dir-tourneD-01` à zéro.
2. Faire suivre à `mimic_pince` le topic `controller_state` au lieu du topic déprécié.
3. Instruire `rear_m = 0,0`.
4. Implémenter la proposition V3 (permis, état, armement) et la déployer avec l'opérateur.
5. Test au sol du facteur de base, puis HIL Jetson.
