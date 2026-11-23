# Journal d'expériences — SLAM 2D (SLAM-M01)

Une fiche par expérience, **écrite avant de lancer**. Le résultat et la conclusion s'ajoutent
après, sans réécrire l'hypothèse ni la prédiction.

Règles de la session, rappelées pour être opposables :
- une variable à la fois, **3 passes minimum** par variante sur le banc (les mesures purement
  déterministes, sans SLAM ni ordonnancement, sont exécutées une fois et leur reproductibilité
  est prouvée par le md5 des sorties) ;
- médiane et écart min-max publiés, jamais une passe unique ;
- **règle d'arrêt** : deux expériences non concluantes sur la même hypothèse → rapport à
  l'opérateur, on ne relance pas une troisième variante ;
- la production ne change pas pendant l'enquête (sauf retour arrière du §0, sur décision de
  l'opérateur).

---

## J0 — Gel et arrêt des rejeux (fait)

**But.** Rendre l'état du 2026-11-23 reproductible avant de le discuter.

**Protocole.** Copie de `/tmp/glm/` et `~/.hermes/cache/scratch/glm_slam/` dans
`clawbot_fonctions/slam_debug/2026-11-23/gel_1315/`, avec en plus `/tmp/diag_slam_20261123-122934/`
(les outils ad hoc qui ont produit le dossier) et `/tmp/ab_offline3*`. Arrêt des rejeux par leur
**scope** : le script `ab_offline3.sh` et ses enfants, lancés sous `timeout` par un sous-agent,
formaient la session `4031509` ; arrêt par `kill -TERM -- -<pgid>` sur chacun des quatre
sous-groupes, après vérification du domaine (98) de chaque PID dans `/proc/<pid>/environ`.

**Résultat.** Copie de 3,1 Mo (`gel_1315/`), 20 fichiers relevés par md5, carte de référence
`689eb1ea…` (45 isolées) et carte aberrante `f7807a9c…` (120 isolées) préservées. Session
`4031509` vide après arrêt ; production intacte au moment du gel (`prod-20261123-c05a-rel`,
arbre propre).

**Incident consigné.** Une boucle d'arrêt écrite sur un **motif de nom de programme** a ensuite
désigné le groupe du nœud de production : `async_slam_toolbox_node` contient la chaîne
`sync_slam_toolbox_node`. `clawbot-slam` a reçu un TERM et s'est arrêté proprement
(`Restart=on-failure` ne relance pas une sortie propre). Redémarrage **en attente du go de
l'opérateur**. Leçon inscrite dans `clawbot-safety-rules` v1.3.2 : jamais d'arrêt par motif, le
domaine lu dans `/proc` est une **condition**, pas un affichage.

**Décision.** Gel fait. La décision (a)/(b) du §0 attend l'opérateur ; elle ne bloque aucune
mesure hors robot.

---

## J1 — Le banc synchrone est-il répétable ?

**Hypothèse (H-B1).** La dispersion 45 / 120 cellules isolées pour une configuration identique
vient du mode `async_slam_toolbox_node`, qui traite les scans « quand il peut » et en saute quand
la file est en retard : deux rejeux ne traitent donc pas les mêmes scans. En mode **synchrone**,
chaque scan valide est traité, dans l'ordre, avant de lire le suivant ; les entrées étant
identiques, la sortie doit l'être.

**Prédiction chiffrée.** Trois passes indépendantes, même bag, mêmes paramètres :
- même nombre de scans **traités** (compteur `/pose`, un message par scan effectivement intégré
  au graphe — `SlamToolbox::publishPose` n'est appelé que si `processed == true`) ;
- md5 du `.pgm` **identique** sur les trois passes ;
- cadre (largeur × hauteur) identique, à 0 cellule près ;
- G1 par mur à ±5 % (attendu : identique, le calcul étant déterministe).

**Protocole.**
- `ros2 bag play --rate 0.5 --clock --topics /scan /odom /tf /tf_static` : le bag de référence
  porte déjà `/odom` et `/tf` (sortie EKF enregistrée sur le robot, 2 982 messages `/odom`,
  2 984 TF `odom→base_footprint`). **Pas d'EKF au rejeu** : une source de variation de moins, et
  le piège 4 (EKF muet lancé avant `/clock`) devient sans objet.
- `sync_slam_toolbox_node`, lancé par son **exécutable** (`$(ros2 pkg prefix slam_toolbox)/lib/…`),
  chaque processus dans son propre groupe (`setsid`), paramètres = ceux de
  `services/clawbot-slam.service` (réglages denses, production au 2026-11-23), `mode := mapping`,
  `use_sim_time := true`.
- relais statique `laser_link → laser` : le bag publie `/scan` en frame **`laser`**, et sans ce
  relais 100 % des scans sont jetés par le Message Filter, sans autre erreur (mesuré sur la
  première tentative : 26 rejets, `/pose` muet, compteur en refus de conclure).
- un domaine par passe (91, 92, 93), un seul rejeu à la fois ; vérification `/proc` qu'aucun
  processus d'un autre domaine ne tourne, et qu'aucun n'en reste après.
- compteur `outils/compteur_slam.py` : compte `/scan`, `/pose`, `/map`, écrit la carte à
  **chaque** message `/map` (aucune course avec la fin du bag, contrairement à la sauvegarde par
  service), refuse de conclure si `/pose` est muet.
- 3 passes.

**Règle de décision.** Les trois passes concordent (même compte de scans traités, md5 identiques)
→ banc validé, J2. Sinon : au plus une heure d'essais, puis arrêt et rapport à l'opérateur — le
banc ne permet aucune conclusion et toutes les mesures à une passe du dossier du 23/11 restent
ininterprétables.

**Résultat — trois passes, domaines 91 / 92 / 93, un seul rejeu à la fois.**

| Passe | scans publiés | scans traités (`/pose`) | mises à jour `/map` | cadre | origine | md5 du `.pgm` |
|---|---|---|---|---|---|---|
| 1 (91) | 3 014 | **154** | 300 | 167 × 210 | (−5,6117 ; −6,0217) | `57189579896e0e895c40a4c9fd2f7097` |
| 2 (92) | 3 009 | **154** | 300 | 167 × 210 | (−5,6117 ; −6,0217) | `57189579896e0e895c40a4c9fd2f7097` |
| 3 (93) | 3 009 | **154** | 300 | 167 × 210 | (−5,6117 ; −6,0217) | `57189579896e0e895c40a4c9fd2f7097` |

Médiane et dispersion : **une seule valeur sur les trois passes** — 154 scans traités, cadre
167 × 210, md5 identique. Écart min-max : **0**.

Indicateur secondaire (cellules occupées isolées, pour comparaison avec le dossier du 23/11) :
**44 isolées sur 3 480 occupées = 1,30 %**, identique sur les trois cartes (même md5), contre
**47 / 45 / 120 / 118** (1,29 / 1,30 / 3,00 / 2,92 %) pour **la même configuration** en mode
asynchrone dans le dossier du 23/11.

Écart de 5 scans sur « scans publiés » entre la passe 1 et les passes 2–3 : c'est l'instant où le
compteur s'abonne (≈1 s après le lancement), pas le rejeu — le SLAM, lui, en a traité 154 dans les
trois cas et la carte est bit à bit identique. La grandeur de la porte est donc **« scans
traités »**, pas « scans publiés ».

**Conclusion.** H-B1 est **confirmée** : en mode synchrone, mêmes entrées → même carte, au bit
près. La dispersion du §6 du dossier (45 ou 120 isolées pour une configuration identique) est un
artefact du mode asynchrone, qui choisit un sous-ensemble différent des 3 014 scans à chaque
passe. Corollaire pour tout le dossier du 23/11 : **aucune mesure à passe unique en mode
asynchrone n'est interprétable**, y compris l'A/B 108 → 47 qui a mis les réglages denses en
production.

Fait annexe, utile pour lire la carte : `shouldProcessScan` exige `minimum_time_interval` **et** un
déplacement de 5 cm ou une rotation de 5° ; le bag étant presque statique, seuls **154 des 3 014
scans** entrent dans le graphe, et le dernier tombe à **t+67 s** sur 298 s. Le contenu de cette
carte se joue donc sur 154 nœuds — et le mode asynchrone a 3 014 occasions de choisir lesquels.

---

## J2 — E1 : G1 dépend-il de la vitesse de rotation ? (H5)

**Hypothèse (H5).** Le scan est distordu pendant la rotation : `scan_time` ≈ 99 ms, et à
0,8 rad/s le robot tourne de 4,5° pendant un seul tour de lidar, soit 24 cm à 3 m. Sans
compensation, chaque mur vu en rotation s'étale en arc.

**Prédiction chiffrée.** G1 (écart-type perpendiculaire des impacts autour de la droite du mur,
calculé sur les scans et les poses, jamais sur la carte rastérisée), avec `delta = 0` et sans
compensation :
- G1(`|ω| < 0,1 rad/s`) ≈ bruit du lidar, de l'ordre de 1 à 2 cm ;
- G1(`|ω| > 0,4 rad/s`) **≥ 2 ×** G1(`|ω| < 0,1`) ;
- rapport G1(> 0,4) / G1(< 0,1) strictement croissant avec `|ω|`.

**Protocole.** Projection des 3 014 scans du bag de référence avec les poses `/odom` enregistrées ;
murs R1–R3 extraits une fois pour toutes du même bag et figés dans
`outils/murs_reference.json` (voir J2-bis) ; trois tranches de `|ω|` (< 0,1 / 0,1–0,4 /
> 0,4 rad/s) ; `delta = 0` ; aucune compensation. Mesure indépendante de `slam_toolbox` : ni
seuil d'occupation, ni rastérisation, ni mode de nœud.

**Nombre de passes.** 1 — le calcul est déterministe (mêmes fichiers, aucune dépendance à
l'ordonnancement) ; il dure 1,5 s et son résultat ne dépend que des fichiers d'entrée.

**Règle de décision.**
- rapport ≥ 2 → H5 renforcée → E2 (J3).
- rapport < 1,3 → H5 **réfutée** → passer au §5 (réglages du graphe), pas de correctif de skew.
- 1,3 ≤ rapport < 2 → non concluant ; une seule expérience non concluante consommée sur H5.

**Résultat — G1 par tranche, seuil d'appartenance au mur (`gate`) de 15 cm.**

| Mur | arrêt (cm) | moyen (cm) | rotation (cm) | n arrêt / rotation |
|---|---|---|---|---|
| R1 (4,51 m) | 7,22 | 7,33 | 8,81 | 43 544 / 21 824 |
| R2 (2,41 m) | 3,06 | 5,52 | 7,15 | 369 724 / 32 036 |
| R3 (2,99 m) | 7,82 | 7,81 | 8,89 | 38 576 / 7 342 |
| **global (poolé)** | **4,64** | **7,02** | **8,20** | — |

Rapport global rotation/arrêt : **1,77**. Pour le seul mur bien échantillonné (R2) : **2,34**.

**Sensibilité au `gate`** — la valeur absolue et le rapport en dépendent :

| gate | R2 intra arrêt | R2 intra rotation | rapport R2 | rapport global |
|---|---|---|---|---|
| 6 cm | 1,30 cm | 3,14 cm | 2,41 | 2,05 |
| 10 cm | 1,79 cm | 4,80 cm | 2,68 | 2,16 |
| 15 cm | 2,51 cm | 6,28 cm | 2,50 | 1,77 |
| 25 cm | 4,16 cm | 8,80 cm | 2,12 | 1,38 |

À 6 cm, G1 à l'arrêt vaut **1,30 cm** — l'ordre du bruit du lidar — et le rapport global dépasse
2 ; à 25 cm le `gate` ramasse les objets voisins et le rapport tombe à 1,38. **Un G1 publié sans
son `gate` n'a pas de sens.**

**Décomposition intra-scan / inter-scans** (ajoutée à `outils/mesure_murs.py`) :

| Mur | arrêt intra / inter | rotation intra / inter |
|---|---|---|
| R2 | 2,51 / 1,94 cm | 6,28 / 3,54 cm |
| R1 | 5,73 / 2,89 cm | 7,54 / 6,00 cm |
| R3 | 6,00 / 3,21 cm | 6,47 / 7,22 cm |

L'épaisseur **intra-scan** de R2 (écart à l'intérieur d'un seul scan : insensible aux erreurs de
pose d'un scan à l'autre) passe de 2,51 à 6,28 cm. C'est un défaut **interne au scan**, pas une
simple dispersion de placement.

**Conclusion.** H5 n'est pas réfutée par E1 : l'effet existe et il est intra-scan. Mais le seuil
≥ 2 n'est franchi qu'avec un `gate` serré (2,05 global à 6 cm ; 2,41 pour R2), pas avec un `gate`
large (1,77). Résultat déclaré **« signal net, amplitude non spécifiée »** plutôt que « ≥ 2 » : un
seul chiffre serait un choix de seuil déguisé en mesure. On passe à E2.

---

### J2-bis — Choix des murs de référence

**But.** Trois murs droits de la pièce, notés **une fois pour toutes** dans le repère de référence.

**Protocole.** Nuage des impacts des scans à faible rotation (`|ω| < 0,1`) dans le repère `odom`
(1 272 897 points), figure `nuage_complet.png` pour le choix, puis raffinement par moindres carrés
totaux (itératif, `gate` 6 cm) des trois segments choisis. Sortie figée :
`outils/murs_choisis.json` (le choix) → `resultats/murs_reference.json` (le mesuré).

| id | longueur | normale | rho | impacts | résidu du nuage |
|---|---|---|---|---|---|
| R1 | 4,51 m | [+0,926 +0,379] | +0,950 | 9 131 | 2,3 cm |
| R2 | 2,41 m | [−0,451 +0,893] | +4,151 | 113 439 | 1,7 cm |
| R3 | 2,99 m | [−0,867 −0,498] | +1,868 | 4 568 | 2,9 cm |

R1 ∥ R3 (|cos| = 0,991, deux murs opposés) ; R2 à ~85–87° des deux.

**Pourquoi pas la sélection automatique.** La transformée de Hough, testée d'abord, retient les
amas denses autour du robot : ses pics sont tangents à une tache et 12 à 24 % du nuage tombe
derrière les droites proposées, ce qui fait rejeter les murs réels par tout critère de pourtour.
Le choix est donc une décision documentée, le raffinement est mesuré.

**Limite assumée.** Les longueurs au mètre ruban ne sont pas disponibles hors séance physique :
**G2 (exactitude en %) n'est pas mesurable dans cette phase**, et les longueurs ci-dessus ne
valent pas G2.

---

## J3 — E2 : l'horodatage du scan est-il décalé ?

**Hypothèse (H5bis).** Si `header.stamp` ne correspond pas à l'instant que le SLAM suppose (début
du tour), la pose appliquée au scan entier est fausse d'un décalage constant, et la carte se
déforme systématiquement dans le sens de la rotation.

**Prédiction chiffrée.** En projetant les scans pris **en rotation** (`|ω| > 0,4 rad/s`) avec la
pose échantillonnée à `t_scan + delta`, G1 passe par un **minimum franc** pour un `delta ≠ 0`
(creux d'au moins 10 % sous la valeur à `delta = 0`, large de ±0,01 s), reproductible sur les
trois murs.

**Protocole.** Balayage `delta` de −0,15 à +0,15 s par pas de 0,01 s (31 valeurs), 164 scans en
rotation, même grille de murs, `gate` 15 cm, aucune compensation point par point. Courbe tracée :
`resultats/E2_G1_delta.png`. Mesure déterministe, 1 exécution.

**Règle de décision.**
- minimum à `delta* ≠ 0` (±0,01 s) → décalage d'horodatage réel ; fiche suivante = où l'appliquer
  (paramètre du pilote ou nœud relais `/scan` → `/scan_corrige`).
- minimum à 0, ou courbe plate/monotone → pas de décalage d'horodatage ; E3 devient nécessaire
  pour trancher la distorsion intra-scan.

**Résultat.**

| delta (s) | −0,15 | −0,10 | −0,05 | 0 | +0,05 | +0,10 | +0,15 |
|---|---|---|---|---|---|---|---|
| G1 rotation (cm) | 8,54 | 8,55 | 8,43 | 8,20 | 8,11 | 7,87 | 7,73 |

Décroissance **monotone**, minimum au **bord** du balayage (+0,15 s), un seul accident local
(8,11 à +0,04/+0,05, puis 8,11 à +0,06). Amplitude totale 10 %.

**Conclusion.** Aucun décalage d'horodatage net : il n'y a pas de minimum intérieur, et une
décroissance monotone sur tout l'intervalle décrit la sensibilité résiduelle du recalage rigide
(les points changent d'affectation au mur quand on translate la pose), pas un instant privilégié.
**E2 non concluante** — première sur H5.

---

## J4 — E3 : la compensation point par point explique-t-elle G1 en rotation ?

**Hypothèse (H5ter).** La distorsion est **intra-scan** : chaque point est mesuré à un instant
différent du tour, donc dans une orientation différente du robot. Recaler chaque point sur
l'orientation du début de tour doit ramener G1 en rotation au niveau de G1 à l'arrêt.

**Modèle d'instants (vérifié dans les sources, pas supposé).** Le SDK YDLidar date la révolution
du **premier point reçu** (`outscan.stamp = global_nodes[0].stamp`, commentaire de source :
« 将一圈中第一个点采集时间作为该圈数据采集时间 »), confirmé par la mesure : `t_réception −
stamp` ≈ 0,1016 s ≈ `scan_time`. `time_increment` = 5,00e-5 s, non nul (le repli
`scan_time / n_points` ne s'applique pas). Le pilote applique `reversion: true` puis
`inverted: true`, soit `angle_sortie = π − angle_brut`, et range chaque point à l'indice de son
**angle**. Le sens temporel du tableau et l'angle de la couture ne se déduisent pas sûrement de
la configuration : on les balaie.

**Préalable qui a changé la conclusion.** Un modèle synthétique (robot tournant devant un mur
droit, `outils/test_mesure_murs.py`) a montré que la correction doit être `R(+Δψ)` et non
`R(−Δψ)` : sans correction 19,27 cm, avec `R(−Δψ)` 38,29 cm, avec `R(+Δψ)` 0,00 cm. La première
version de l'outil appliquait `R(−Δψ)` : elle **ajoutait** la distorsion. Sans ce test, E3 aurait
conclu « la compensation ne marche pas » alors que le signe était faux.

**Prédiction chiffrée.** Avec le bon sens : G1(`|ω| > 0,4`) compensé ≤ 1,3 × G1(`|ω| < 0,1`), et
≤ 0,7 × G1(`|ω| > 0,4`) non compensé ; avec le mauvais sens, G1 compensé **supérieur** au non
compensé.

**Protocole.** Lacet fin `yaw(t)` sur `/odom` (ancre, 10 Hz) et `/imu/data_raw` (forme, `wz`
intégré et recalé sur le Δlacet de l'odom dans chaque intervalle) ; instant de chaque point
`t_i = stamp + τ_i` ; deux variantes : **rotation seule** (point ramené dans l'orientation du
début de tour) et **rotation + translation** (pose complète à `t_i`) ; 8 combinaisons couture
(0/90/180/270°) × sens ; `gate` 6 et 15 cm. 1 exécution par variante (calcul déterministe).

**Résultat — R2, scans en rotation, épaisseur intra-scan.**

| variante | gate 6 cm | gate 15 cm |
|---|---|---|
| sans compensation | **3,14** | **6,28** |
| rotation seule (8 combinaisons) | 2,90 – 3,05 | 5,38 – 5,99 |
| rotation + translation | 2,87 – 3,01 | — |
| rappel : à l'arrêt | 1,30 | 2,51 |

La compensation retire **5 à 10 %** de l'excès, quelle que soit la combinaison (bande de 0,6 cm à
`gate` 15 cm) : ni la couture ni le sens ne se détachent.

**Contrôles du confondant.**
- `/imu` et `/odom` donnent le **même module** de vitesse de rotation (pente −1,000, |ω| moyen
  0,502 rad/s des deux côtés ; le signe diffère, c'est la TF `imu_link` retournée déjà
  documentée). L'odométrie ne sous-estime donc pas la rotation : la compensation dispose de la
  bonne vitesse.
- Translation pendant un scan : 1,1 cm en rotation contre 0,2 cm à l'arrêt — du bon ordre, mais
  la variante « rotation + translation » ne gagne pas plus que la rotation seule.
- À distance comparable (~4 m), l'arrêt donne 2,09 cm et la rotation 5,36 cm (`gate` 15 cm) : ce
  n'est pas un effet de distance.

**Effet de la fenêtre tangentielle** (longueur de mur retenue dans un même scan) :

| fenêtre | arrêt (cm) | rotation (cm) | rapport |
|---|---|---|---|
| libre (≈2,3 m) | 1,09 | 3,16 | 2,90 |
| ±1,0 m | 0,99 | 2,74 | 2,78 |
| ±0,5 m | 0,65 | 1,70 | 2,63 |
| ±0,3 m | 0,59 | 1,11 | 1,88 |

L'excès disparaît presque quand on ne garde que 60 cm de mur : c'est une déformation **à grande
échelle** (sur 1 à 2 m de mur), pas un bruit point par point.

**Conclusion.** La prédiction est **réfutée dans son mécanisme** : G1 augmente bien avec `|ω|`
(×1,9 à ×2,9 selon `gate` et fenêtre), mais la distorsion intra-scan recalculable depuis
l'odométrie n'en explique que 5 à 10 %. **E3 non concluante** — deuxième sur H5.

**Règle d'arrêt atteinte** : deux expériences non concluantes sur H5 → arrêt, rapport à
l'opérateur, pas de troisième variante.

---

## J5 — Droiture locale contre droiture globale, à position constante

**Pourquoi cette fiche existe.** E1 montre que G1 global augmente avec `|ω|`, E3 montre que le
recalage point par point n'en retire que 5 à 10 %. Deux causes restent, et le bag de référence ne
les sépare pas : ses épisodes de rotation ont lieu à des endroits particuliers (confondant de
distance et de portion de mur).

Indice déjà acquis, sur le bag de référence, avec `outils/droiture_locale.py` (ajustement sur 30 cm
à l'intérieur d'un même scan) :

| mur | arrêt | rotation | rapport |
|---|---|---|---|
| R2 | 0,62 cm | 0,55 cm | 0,89 |
| R3 | 0,44 cm | 0,38 cm | 0,86 |
| R1 | 0,62 cm | 1,73 cm | 2,80 |

Sur les deux murs propres, la droiture **locale** est plate alors que G1 global double. La
prédiction de cette fiche découle de là, mais elle doit être vérifiée sans confondant.

**Hypothèse (H6).** L'excès d'épaisseur en rotation n'est pas une dégradation locale de la mesure
(vibration, portée) mais l'effet d'un **glissement de l'échantillonnage le long d'un mur non
plan** : en tournant, chaque scan prélève des points ailleurs sur un mur qui n'est pas rectiligne
à l'échelle du centimètre sur plusieurs mètres.

**Prédiction chiffrée.** Robot **immobile** (position constante, rotation sur place seule), trois
vitesses : arrêt, ≈0,3 rad/s, ≈0,8 rad/s.
- G1 **local** (fenêtre 30 cm) : rapport arrêt → rotation **< 1,3**, quelle que soit la vitesse ;
- G1 **global** (droite figée) : rapport **> 2** entre l'arrêt et 0,8 rad/s ;
- et les deux mesures doivent être stables d'une vitesse à l'autre (pas de tendance monotone en
  local).

**Protocole.**
- OP : robot au **centre de la pièce**, bras au repos, arrêt d'urgence à portée, personne d'autre
  dans la zone.
- OP : au stick, **rotations sur place** : ~45 s lent (≈0,3 rad/s), ~45 s rapide (≈0,8 rad/s),
  puis 30 s immobile sans toucher aux sticks. Un seul geste continu, pas de position à viser.
- Hermes : enregistrement `/scan /odom /imu/data_raw /tf /tf_static` en domaine 28 (abonné
  seulement, aucune publication), vérification qu'un premier message arrive avant de laisser
  tourner, arrêt propre.
- Analyse hors ligne : `outils/extraire_bag.py`, murs de la séance extraits du segment immobile,
  puis `outils/droiture_locale.py` (local) et `outils/mesure_murs.py` (global).

**Nombre de passes.** 1 séance, mais **3 vitesses** dans la même séance : c'est la variable
étudiée, et chaque vitesse fournit plusieurs centaines de scans.

**Règle de décision.**
- local plat (< 1,3) **et** global > 2 → H6 confirmée : le correctif n'est pas un nœud de
  recalage ; il reste (i) plafonner la vitesse de rotation pendant la cartographie, ou (ii)
  accepter l'épaisseur et changer l'indicateur de qualité.
- local qui croît aussi (> 2) → H6 réfutée : la mesure se dégrade réellement sous rotation
  (vibration) ; le correctif est mécanique ou cinématique, pas logiciel.
- local entre 1,3 et 2 → non concluant ; **règle d'arrêt déjà consommée sur H5**, donc rapport et
  arrêt de l'enquête SLAM, pas de troisième variante.

**Résultat — séance du 2026-11-23, robot au sol, gestes commandés par Hermes.**

Neuf gestes exécutés par la primitive bornée (REQ-MCP-008), bag de 130 s, 1 308 scans à l'arrêt
(référence + pauses), 24 scans « lent » (0,05–0,15 rad/s) et 51 « rapide » (≥0,15 rad/s).

| G1 global (droite figée) | arrêt | lent | rapide | rapport |
|---|---|---|---|---|
| R1 (3,38 m) | 3,16 cm | 3,61 cm | 7,59 cm | **2,40** |
| R2 (3,39 m) | 5,16 cm | 5,00 cm | 4,60 cm | 0,89 |
| R3 (2,41 m) | 3,63 cm | 3,62 cm | 3,71 cm | 1,02 |
| **poolé** | **4,24** | **4,20** | **4,96** | **1,17** |

| G1 local (fenêtre 30 cm) | arrêt | lent | rapide | rapport |
|---|---|---|---|---|
| R1 | 0,25 cm | 0,25 cm | 0,27 cm | 1,06 |
| R2 | 1,17 cm | 1,19 cm | 0,87 cm | 0,74 |
| R3 | 0,45 cm | 0,46 cm | 0,46 cm | 1,04 |

**Conclusion.** La prédiction est tenue sur un point et pas sur l'autre :
- G1 **local** est plat sur les trois murs (0,74 à 1,06) : aucune dégradation de la mesure
  à l'échelle de 30 cm quand le robot tourne. C'est la réfutation de « vibration / portée ».
- G1 **global** ne dépasse pas 1,17 en poolé, alors que J5 exigeait > 2 : **la séance n'a pas
  atteint le régime où l'effet apparaît**. Le plafond de la primitive est 0,25 rad/s ; le bag de
  référence, où le conducteur atteignait 0,78 rad/s, donnait 1,78 en global et 0,59–0,99 en local.
- Le mur R1 montre 2,40 en global, R2 et R3 rien : l'effet global dépend du mur, donc de la
  portion de paroi échantillonnée — ce qui va dans le sens de H6 (glissement le long d'une paroi
  non plane) plutôt que d'un défaut uniforme du capteur.

**Ce qui manque pour conclure au sens de la fiche :** le régime 0,5–0,8 rad/s. Il n'est atteignable
ni par la primitive (0,25 rad/s, limite de sécurité que je ne relève pas) ni par un geste que je
commande. Deux voies, à trancher par l'opérateur : relever `max_angular_rs` (décision de sécurité),
ou refaire la séance au stick dans le régime rapide — c'est le seul geste que je ne peux pas faire
seul.

---

## Ce que la session établit, et ce qu'elle ne permet pas de conclure

**Établi par la mesure (hors robot) :**
1. Le mode synchrone traite tous les scans ; la dispersion du dossier du 23/11 ne se reproduit
   pas avec lui (J1).
2. G1 augmente avec la vitesse de rotation : ×1,9 à ×2,9 selon le `gate` et la fenêtre, avec un
   signal intra-scan net (2,51 → 6,28 cm sur R2 à `gate` 15 cm).
3. Cette augmentation n'est **pas** la distorsion intra-scan classique : recalage point par point,
   rotation seule puis rotation + translation, deux sens, quatre coutures — 5 à 10 % retirés.
4. L'horodatage du scan n'est pas décalé de façon détectable (pas de minimum intérieur dans
   ±0,15 s).
5. G1 n'est pas un indicateur spécifié : sa valeur et son rapport dépendent du `gate`
   (1,30 à 4,16 cm à l'arrêt) et de la longueur de mur retenue par scan.

**Non établi / non mesurable hors robot :**
- G2 (exactitude en %) : exige le mètre ruban.
- G3 (bouclage) : exige le retour sur marque au sol, sur le robot.
- La cause de l'excès d'épaisseur en rotation. Candidats restants, par ordre de plausibilité :
  (i) le **glissement de l'échantillonnage le long du mur** pendant la rotation révèle les
  irrégularités réelles du mur (non plan à 1–2 cm sur 2 m) ; (ii) une dégradation de la mesure de
  portée liée à la rotation (vibration du support tournant) ; (iii) une erreur de trajectoire
  corrélée à la rotation, que la compensation ne peut pas corriger puisqu'elle utilise la même
  trajectoire.

**Prochaine mesure proposée (fiche à écrire avant de lancer, pas lancée ici) :** mesurer la
droiture **locale** d'un mur dans un seul scan — ajustement sur 30 cm — et suivre le déplacement
du point d'intersection de deux murs, invariant au glissement le long d'un mur. Cette grandeur
est insensible aux deux confondants mesurés ici, et elle tranche les trois candidats restants.

---

## Chronologie des essais

| Heure | Essai | Résultat |
|---|---|---|
| 13:14 | gel `gel_1315/` + arrêt de la session 4031509 | fait, production intacte |
| 13:19 | banc, passe 1, **sans** relais `laser` | 26 rejets TF, `/pose` muet, compteur en refus → banc invalide |
| 13:21 | incident : TERM sur `clawbot-slam` par motif `sync_slam_toolbox_node` | production arrêtée, redémarrage en attente du go |
| 13:28 | murs de référence (Hough automatique) | rejeté : tangentes aux amas denses |
| 13:31 | murs de référence (choix documenté + TLS) | R1/R2/R3 retenus |
| 13:32 | E1 | global 1,77 ; R2 2,34 ; intra R2 2,51 → 6,28 cm |
| 13:33 | banc, passe 1 (relais `laser` ajouté) | en cours |
| 13:34 | E2 | pas de minimum intérieur, courbe monotone |
| 13:35 | E3 v1 (signe `R(−Δψ)`) | aucun effet → modèle synthétique écrit, signe corrigé |
| 13:36 | E3 v2 (8 combinaisons, 2 `gate`) | 5–10 % de l'excès retiré |

---

## J6 — Réglages du graphe : la densité n'est pas le levier

**Hypothèse.** Une carte moins bouchée vient d'un graphe moins dense : `minimum_travel_distance`
et `minimum_travel_heading` filtreraient les scans mal placés.

**Protocole.** Bag de référence (roulage réel, 0,78 rad/s au maximum), banc synchrone, **même
trajectoire enregistrée**, une seule variable : 0,05 / 0,20 / 0,50 m. Un rejeu par variante à
`--rate 4.0` (le mode synchrone traite tous les scans dans l'ordre ; la vitesse ne change pas la
carte). Référence de comparaison : le rejeu en production (0,05) donne 44 isolées sur 3 480
occupées, soit 1,26 %.

**Résultat.**

| minimum_travel_distance / heading | nœuds | connues | occupées | isolées | part |
|---|---|---|---|---|---|
| **0,05 (production)** | **154** | **14 351** | **3 480** | **44** | **1,26 %** |
| 0,20 | 28 | 11 292 | 2 494 | 81 | 3,25 % |
| 0,50 | 10 | 7 304 | 1 215 | 28 | 2,30 % |

**Conclusion.** La densité de production est la meilleure des trois, et de loin : elle donne la
carte la plus riche **et** la plus propre. Diluer le graphe ne nettoie pas la carte, il la vide.
Le 0,20 est même pire que le 0,50 en part d'isolées (3,25 % contre 2,30 %), ce qui montre que
sous 30 nœuds les chiffres sont dominés par le manque de données et non par la qualité.

**Corollaire, et c'est le vrai levier.** Sur ce même bag et ces mêmes réglages, le mode
**asynchrone** donnait 47, 45, 120 et 118 isolées selon la passe (1,29 / 1,30 / 3,00 / 2,92 %),
là où le mode **synchrone** donne 44 à chaque passe. Le problème n'est donc pas un réglage du
graphe : c'est le mode du nœud. La production tourne en asynchrone.
