# Rejeu base / rotation / bras sur la frontière commune — 2027-01-01

Branche `feat/safety-state-p2-01`, commit `c1c6749`. Simulation, conteneur
`clawbot/lab-desktop:humble-carto`, domaine 30, `IGN_PARTITION=frontiere4`, un seul Gazebo.
Commande : `ros2 launch clawbot_sim sim.launch.py backend:=sim headless:=true
monde:=piece.sdf pose_initiale:=transport autorite:=etat odometrie:=pont`.

`odometrie:=pont` est le mode dégradé assumé : l'image de la station ne fournit pas
`robot_localization`, donc l'EKF du contrat ne peut pas y tourner (cf.
`docs/architecture/frontiere-materielle.md`, §3 et §4).

## Verdict : NON CONFORME, et la moitié base est bonne

| Critère | Mesure | Verdict |
|---|---|---|
| `/odom` produite par la chaîne du contrat | état publié avec `permis_base` vu en 6 s | tenu |
| base 0,30 m ± 2 cm | **0,3052 m** (+5,2 mm) | tenu |
| rotation 90° ± 2° | **1,5906 rad** (+1,14°) | tenu |
| réservation ouverte à la demande de bras | `true` | tenu |
| permis de base « blocked » pendant la réservation | `"blocked"` | tenu |
| le bras bouge par l'action | **angles identiques avant/après** : 90, 180, 0, 0, 90, 149 | **échoué** |
| base immobile pendant le geste | **0,2352 m** | voir ci-dessous |

## Série du 2027-01-01 (après le premier correctif) : 0 conforme sur 5, mais deux mesures acquises

| Attendu | Mesuré | Preuve |
|---|---|---|
| Désarmé : permis « blocked » | **non mesuré** — la préparation arme la base avant la sonde | `serie/essai-*.json`, `chaine.etat_initial` |
| base 0,30 m ± 2 cm | **0,3024 à 0,3040 m** (5/5) | `serie/essai-*.json` |
| rotation 90° ± 2° | **0,42 à 1,09°** d'écart (5/5) | `serie/essai-*.json` |
| bras refusé si la base roule | **`BASE_EN_MOUVEMENT`** (5/5) | `serie/essai-*.json` |
| geste par l'action | réservation jamais accordée | `serie/essai-*.json` |
| **mort du nœud d'état en déplacement** | **arrêt en 0,271 / 0,320 / 0,338 / 0,301 / 0,321 s**, moyenne **0,31 s**, commande de vitesse maintenue pendant la mesure, aucun état publié depuis 0,83-0,87 s | `serie/mort-1..5.json` |

Le délai d'arrêt est cohérent avec la validité du permis (0,25 s) plus un cycle de réflexe
(20 ms) et la chaîne de mesure : c'est le permis expiré qui arrête la base, pas la disparition
de la commande — celle-ci continuait d'être publiée.

## Le bras ne bougeait pas — parce que `servos_simules` parlait un autre langage

Les angles mesurés sont **rigoureusement identiques** avant et après le geste. La chaîne a
pourtant été franchie dans l'ordre : but accepté par `arm_trajectory_server`, réservation
ouverte, `arm_guard` qui laisse passer, `servos_simules` qui publie vers `bras_controller`.

**Ma première conclusion était fausse et je la corrige ici.** J'avais écrit que « le bras
simulé n'a jamais bougé » et que c'était un défaut antérieur. Les preuves déjà versées disent
le contraire : `docs/preuves/2027-01-01-carto/b9-pince.json` montre les articulations de la
pince parcourir 0,265 rad sur 2 129 échantillons, et `b10-moveit.json` montre les quatre buts
planifiés puis atteints. Le bras simulé bouge — quand on lui parle directement.

La cause réelle est dans mon nœud : `/arm/servo_cmd_safe` porte **`[servo, angle]`, un servo par
message** (`base_driver.py:252-257` : `msg.data[0] = servo_id`, `msg.data[1] = angle`), pas six
angles d'un coup. `servos_simules` envoyait une trajectoire à six articulations ; le
contrôleur la rejetait — « Joints on incoming trajectory don't match the controller joints » —
et rien ne bougeait. Ce n'était donc **ni** un défaut de Gazebo, **ni** un défaut de
`gz_ros2_control`, **ni** un problème de gain : c'était mon erreur de contrat, et elle masquait
le fait que ce chemin n'avait jamais été éprouvé.

`arm_trajectory_server` a de son côté répondu SUCCÈS sans jamais comparer les angles mesurés à
ceux demandés : c'est ce qui a rendu la panne silencieuse pendant deux rejeux.

## Les 0,2352 m de base : mon critère était faux, pas la sûreté

Il faut le dire clairement, parce que le chiffre ressemble à une faute grave.

La réservation s'ouvre à la **demande** de bras, puis se referme quand le bras est revenu en
transport et au repos depuis 0,5 s. Ici le bras n'a jamais quitté le transport — il ne pouvait
pas bouger. La réservation s'est donc refermée **0,5 s après son ouverture**, le permis est
revenu à `autonomous`, et c'est ensuite que ma sonde a commandé la base, après avoir attendu
20 s un mouvement de bras qui ne venait pas.

Autrement dit : **base et bras n'ont jamais été autorisés ensemble** ; c'est mon instrument qui
a mesuré le déplacement après la fin de la réservation. La sonde doit mesurer la base *pendant*
la fenêtre de réservation, pas après l'avoir attendue.

## Ce que ce rejeu a réellement appris

1. L'interblocage de la réservation est corrigé : la demande part de la commande, pas de
   l'angle mesuré (`c1c6749`).
2. Le nœud d'état et le garde du bras se parlent : réservation accordée, permis bloqué.
3. La base et la rotation ne régressent pas sur la nouvelle chaîne.
4. Le bras simulé est le verrou suivant, et il est antérieur à ce chantier.

## Fichiers

`mesure.json` — la mesure brute du rejeu (phases, angles, déplacements).

## Série neuve du 2027-01-01 : **base et permis conformes, geste non conforme**

> **Relecture du 2027-01-01, 23 h 50 : le critère « geste » n'est pas tenu, 0/5.** Le but
> `[0.35, -0.30, 0.20, 0, 0]` rad vaut `[110, 73, 101, 90, 90]` degrés servo ; la mesure est
> `[105, 143, 34, 37, 90]`, identique cinq fois : le bras s'est figé à mi-course (« state tolerance
> violation »), et l'action a répondu `error_code: 0`. La sonde vérifiait seulement que le bras
> avait bougé. Causes : but à un seul point envoyé d'un coup par `arm_trajectory_server`, et
> `servos_simules` qui relançait le mouvement à chaque message. Les dix autres critères restent
> acquis. Série « geste » à refaire avec la sonde corrigée (`bras_arrive`, `bras_revenu`).

Série refaite avec la sonde versée au dépôt (`scripts/frontiere/`), la préparation **sans**
armement, et le retour au transport calculé depuis la pose mesurée. Cinq essais, un Gazebo
neuf par essai, `autorite:=etat`, `odometrie:=ekf`.

| Critère | Attendu | Mesuré (essais 1 à 5) |
|---|---|---|
| désarmé, avant armement | permis « blocked », `/cmd_vel/skill` sans effet | `blocked`, **0,000 m** de déplacement, 5/5 |
| armement | `ARMED_AUTONOMOUS` | 5/5 |
| base | 0,30 m ± 2 cm | 0,3050 / 0,3050 / 0,3050 / 0,3085 / **0,3129** m |
| rotation | 90° ± 2° | écart 1,21 / 1,41 / 1,08 / 0,81 / 1,08° |
| bras demandé en mouvement | refus `BASE_EN_MOUVEMENT` | 5/5 |
| geste par la chaîne gardée | `error_code: 0`, angles mesurés ≠ angles de départ | `[90,180,0,0,90,149]` → `[105,143,34,37,90,149]`, 5/5 |
| base commandée **pendant** la réservation | déplacement nul | **0,000 m**, permis `blocked`, 5/5 |
| retour au transport | réservation refermée, permis `autonomous` | 5/5 |

Preuves : `serie-neuve/essai-1.json` à `essai-5.json`. Le détail des phases (angles avant et
après, résultat complet de l'action avec `error_code` et `error_string`) est dans chaque fichier.

Deux corrections de ma part ont été nécessaires pour y arriver, et elles sont instructives :

1. la préparation armait la base avant la mesure du « désarmé » — la phase A ne mesurait rien ;
2. le retour au transport envoyait zéro rad, ce qui donne `[90,90,90,90,90,149]` et **non** la pose
   de transport : la réservation restait ouverte. La pose de transport se déduit de la mesure
   initiale et du mapping des servos, elle ne s'écrit pas à la main.

## Série « geste » du 2027-01-01, après le correctif : **5/5 conforme**

Sonde corrigée : le critère compare l'angle **mesuré** à l'angle **demandé**, axe par axe,
tolérance 3°. Geste demandé : `[0.35, -0.30, 0.20, 0, 0]` rad, soit **`[110, 73, 101, 90, 90]`**
degrés servo. Retour demandé : la pose de transport mesurée, `[90, 180, 0, 0, 90]`.

| Essai | Angle demandé (deg) | Angle mesuré (deg) | `ecart_max_deg` | Retour (deg) | `error_code` |
|---|---|---|---|---|---|
| 1 | 110, 73, 101, 90, 90 | 110, 73, 101, 90, 90 | 0,5 | 90, 180, 0, 0, 90 | 0, `""` |
| 2 | 110, 73, 101, 90, 90 | 110, 73, 101, 90, 90 | 0,5 | 90, 180, 0, 0, 90 | 0, `""` |
| 3 | 110, 73, 101, 90, 90 | 110, 73, 101, 90, 90 | 0,5 | 90, 180, 0, 0, 90 | 0, `""` |
| 4 | 110, 73, 101, 90, 90 | 110, 73, 101, 90, 90 | 0,5 | 90, 180, 0, 0, 90 | 0, `""` |
| 5 | 110, 73, 101, 90, 90 | 110, 73, 101, 90, 90 | 0,5 | 90, 180, 0, 0, 90 | 0, `""` |

L'écart de 0,5° est la quantification du message, qui porte des degrés entiers : il n'y a pas de
dépassement, c'est l'arrondi. Les dix autres critères de la frontière restent tenus sur les cinq
essais (permis `blocked` désarmé, base 0,3050-0,3129 m, rotation 0,81-1,41°, refus
`BASE_EN_MOUVEMENT`, réservation, base immobile pendant la réservation, retour au transport).

**« state tolerance violation » : 0 occurrence** dans les cinq `sim.log` — le comptage est fait,
plus aucune poursuite de trajectoire ne décroche.

Preuves : `serie-geste/essai-1.json` à `essai-5.json`.

## Correction de nommage : l'essai « 0/10 » n'était pas B.9

Le fichier `b9-b10/ancien-scenario-pince-0-sur-10.json` portait le nom `b9.json`. **C'est une
erreur de ma part.** Cet essai n'était pas B.9 : c'était `scenario_pince.py`, un scénario de
saisie écrit pour un bras qui n'existe plus. Il envoyait un but de trois articulations
(`arm_joint1` à `arm_joint3`) là où `arm_trajectory_server` en exige cinq, d'où le refus
`objectif arm refuse : articulations ['arm_joint1', 'arm_joint2', 'arm_joint3'], attendu
['arm_joint1', 'arm_joint2', 'arm_joint3', 'arm_joint4', 'arm_joint5']`, et 10 violations de
tolérance côté bras. La mesure est conservée telle quelle ; seul le nom change.

Ce refus est une **protection**, pas un défaut : un but partiel ne doit pas être exécuté. Le
serveur n'a pas été modifié pour l'accepter.

## B.9, B.10 et P5-04 par la chaîne gardée — 2027-01-01

Robot armé, `autorite:=etat`, `odometrie:=ekf`, monde `pince.sdf`, un seul Gazebo.

| Essai | Attendu | Mesuré | Preuve |
|---|---|---|---|
| B.10, quatre buts MoveIt exécutés | 4/4 | **4/4** `execution : SUCCESS`, écarts mesurés 0,5 à 1,0° | `saisie/b10-but.jsonl` |
| B.9, pince à trois poses (`sonde_b9.py`) | 10/10, 0 violation avant la saisie | **10/10 CONFORME**, `ecart_max_rad` ≤ 0,008 (pose « devant »), 0 violation | `saisie/b9.json` |
| P5-04, saisie d'une balle de 4 cm | ≥ 9/10 | **9/10 CONFORME** (critère 9) | `saisie/saisie.json` |
| violations `bras_controller` | 0 | **0** | journal de la session |

Les violations de `pince_controller` pendant le serrage sont attendues et ne comptent pas : la
balle bloque les mors, et le texte rendu le dit — « pince arretee avant la consigne : grip_joint a
95 au lieu de 109 ». C'est le comportement d'une pince qui a saisi, pas un défaut.

### Les dix saisies, une par une

| Essai | Balle avant (x, y) m | Cible (x, y, z) m | Montée (mm) | Résultat | Motif |
|---|---|---|---|---|---|
| 1 | 0,33 / 0,00 | 0,33 / 0,00 / 0,064 | 56,9 | tenue | — |
| 2 | 0,31 / 0,00 | 0,31 / 0,00 / 0,064 | 60,3 | tenue | — |
| 3 | 0,35 / 0,00 | 0,35 / 0,00 / 0,064 | 60,6 | tenue | — |
| 4 | 0,33 / 0,03 | 0,33 / 0,028 / 0,064 | 63,8 | tenue | — |
| 5 | 0,33 / −0,03 | 0,33 / −0,033 / 0,064 | 53,5 | tenue | — |
| **6** | 0,31 / 0,02 | 0,31 / 0,017 / 0,064 | **−120,0** | **perdue** | `balle perdue` |
| 7 | 0,35 / −0,02 | 0,35 / −0,024 / 0,064 | 59,2 | tenue | — |
| 8 | 0,32 / −0,04 | 0,32 / −0,045 / 0,064 | 60,7 | tenue | — |
| 9 | 0,34 / 0,04 | 0,34 / 0,034 / 0,064 | 55,7 | tenue | — |
| 10 | 0,33 / 0,01 | 0,33 / 0,004 / 0,064 | 62,1 | tenue | — |

Les six étapes (`degagement`, `ouverture`, `approche`, `descente`, `fermeture`, `levee`) rendent
`code: 0` à chaque essai ; seule la fermeture porte un texte, et c'est l'arrêt des mors sur la
balle. L'essai 6 est classé, pas relancé : la balle a été **perdue pendant la levée**
(`montee_mm` négative, −120 mm), la prise n'a pas tenu.
