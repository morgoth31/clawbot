# Rejeu base / rotation / bras sur la frontière commune — 2027-01-02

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

## Le bras ne bouge pas en simulation — défaut antérieur, pas une régression

Les angles mesurés sont **rigoureusement identiques** avant et après le geste. La chaîne a
pourtant été franchie dans l'ordre : but accepté par `arm_trajectory_server`, réservation
ouverte par le nœud d'état, `arm_guard` qui laisse passer, `servos_simules` qui traduit et
publie vers `bras_controller`. Rien ne bouge côté Gazebo.

Ce n'est pas nouveau : le 2026-12-31, une trajectoire de 20 s n'avait déjà rien déplacé, et
`gz_ros2_control` journalisait `position_proportional_gain = 0.1` quelle que soit la valeur
demandée. **Le bras simulé n'a jamais bougé.** Tant que ce défaut n'est pas traité, la moitié
« bras » du contrat ne peut pas être démontrée, ni en simulation ni en HIL.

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
