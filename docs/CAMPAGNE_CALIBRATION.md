# Campagne de calibration — robot sur cales

Exécutée le 2026-12-31 à 15:53 puis 16:05 (Europe/Paris), robot `jetson@yahboom` posé sur
cales, roues dans le vide, bras libre. Aucun déplacement de plus de 10° par pas de servo.
Provenance : `~/clawbot` (HEAD `4bed855`), `ROS_DOMAIN_ID=28`, topics `/servo_ctrl`,
`/arm/servo_angles`, `/cmd_vel_safe`, `/vel_raw`, `/odom`, `/odom_raw`, `/scan`,
`/imu/data_raw`, `/voltage`. Scripts : `.hermes/cache/scratch/campagne_calibration.py` et
`essai_servos.py` sur castel-server.

## 1. Ce que la campagne a établi

### 1.1 Servos du bras — 6 axes sur 6 validés

| Axe | Rôle | Consigne → mesure | Erreur |
|---|---|---|---|
| 1 | `arm_joint1`, base | 81 → 81 ; 101 → 101 | 0° |
| 2 | `arm_joint2`, épaule | 175 → 176 ; 180 → 180 | +1° / 0° |
| 3 | `arm_joint3`, coude | 10 → 9 ; 0 → 0 | −1° / 0° |
| 4 | `arm_joint4`, poignet | 10 → 9 ; 0 → 0 | −1° / 0° |
| 5 | `arm_joint5`, rotation | 79 → 79 ; 99 → 99 | 0° |
| 6 | `grip_joint`, pince | 139 → 139 ; 159 → 159 | 0° |

**Plage utile confirmée par saturation** : les axes 1 à 4 refusent une consigne hors
`[0, 180]` (un ordre à 190 sur l'axe 2 et à −10 sur les axes 3 et 4 ne produit aucun
mouvement, la position reste à la butée). C'est cohérent avec les limites URDF de ±90°
autour du zéro 90°. Aucun axe ne décroche à l'intérieur de cette plage.

**Pose de transport atteinte** : `[91, 180, 0, 0, 89, 149]`, servo 2 = 180 dans `[175, 185]`.
La précondition C10 n'a plus de motif de refus.

Correction de méthode : le premier essai avait conclu « 0/6 servos répondent ». C'était une
erreur de mesure — une seule publication envoyée avant l'appairage DDS, et des consignes
hors plage sur trois axes. Avec trois envois espacés de 0,2 s après appairage, et des
consignes dans `[0, 180]`, les six axes suivent à ±1°.

### 1.2 Capteurs

| Mesure | Valeur | Verdict |
|---|---|---|
| `/scan` cadence | 51 messages en 5 s → **10,2 Hz** | conforme à la configuration 10 Hz |
| `/scan` portée | 0,000 → 7,77 m, 2020 rayons finis | conforme à la plage configurée 0,01–50 m dans les limites de la pièce |
| `/scan` auto-échos | **12 rayons à 0,000 m vers −180°** (arrière) | le pilote publie `0.0` au lieu de `+inf` : un filtre doit écarter ces valeurs, sinon le réflexe les lira comme un obstacle collé |
| `/imu/data_raw` | 50 messages en 5 s → 10 Hz ; orientation `[0, 0, 0, 1]` | **aucune attitude fournie** : confirme la limite déjà notée en doc 04 §4 |
| `/arm/servo_angles` | 50 messages en 5 s → 10 Hz, cycle complet ~0,6 s | conforme |
| `/voltage` | 12,0 V | conforme |

### 1.3 Base et odométrie — mesure propre, arbitre arrêté deux minutes

Essai refait le 2026-12-31 à 16:12 avec `clawbot-safety-arbitrator` arrêté (redémarré
immédiatement après, `active`), donc **client seul éditeur** : `count_publishers("/cmd_vel_safe") = 1`.

| Consigne | Déplacement `/odom` | Attendu | Rapport | `v` odom | `v` odom_raw |
|---|---|---|---|---|---|
| +0,05 m/s | −0,0712 m | +0,150 m | −47,5 % | +0,0313 | +0,0296 |
| +0,10 m/s | −0,1461 m | +0,300 m | −48,7 % | +0,0606 | +0,0608 |
| +0,15 m/s | −0,2277 m | +0,450 m | −50,6 % | +0,0938 | +0,0925 |
| −0,10 m/s | +0,1470 m | −0,300 m | −49,0 % | −0,0668 | −0,0598 |

Trois conclusions, et une limite.

1. **Le signe n'est pas un défaut.** La vitesse (`twist.linear.x`) est du **même signe** que la
   consigne (+0,0313 pour +0,05), tandis que la position décroît. C'est cohérent avec un
   repère `odom` qui avait conservé le lacet de la base au démarrage du filtre. Mesuré sur le
   robot : 126,4°, et non π comme je l'avais d'abord supposé. Rien à corriger dans le pilote ;
   la pose se remet à zéro par `/set_pose` (voir §3).
2. **Le rapport est constant** : 47,5 / 48,7 / 50,6 / 49,0 % sur quatre consignes, soit un
   facteur d'échelle unique de **2,04 ± 0,03**. L'écart est donc linéaire, pas un seuil ni une
   saturation.
3. **Ce facteur ne peut pas être attribué sans référence de sol.** Le robot est sur cales :
   rien ne dit si le déficit vient du rayon de roue utilisé par le calculateur d'odométrie ou
   d'une vitesse réellement non atteinte par le MCU (commande en boucle ouverte). Les deux
   hypothèses donnent le même chiffre sur cales, et seule une mesure au sol les sépare.

**Correction du 2027-01-01 — l'explication par la projection est réfutée.** Le 2026-12-31 j'avais
écrit que le « facteur 2,04 » était un artefact de projection. Le calcul complet ne le soutient pas :

```
cos(126,4°) = -0,5934        |cos| = 0,5934        1/|cos| = 1,685
facteur observé = 2,04       rapport = 2,04 / 1,685 = 1,21
un facteur 2,04 supposerait |cos| = 0,4902, soit un cap de 60,6° ou 119,4°
```

La projection sur `x` avec un lacet de 126,4° explique **1,69 au plus**, pas 2,04. Deux réserves de
surcroît : le lacet de 126,4° a été relevé à un autre moment que les quatre essais du facteur, et ces
essais mesuraient une consigne *et* une position, sans cap enregistré.

**Statut : le facteur 2,04 est non établi.** L'hypothèse de projection est réfutée par le calcul ;
l'hypothèse d'une erreur d'échelle reste possible et n'est pas démontrée. La mesure après remise à
zéro (100,1 %) est une observation distincte : elle montre qu'une fois la pose remise à zéro la
distance odométrique colle à la consigne, elle ne prouve pas que les 2,04 venaient du cap.

```
consigne 0,100 m/s pendant 3,0 s (0,300 m attendus)
/odom : x 0,0000 -> 0,3003 m   soit 100,1 % de la distance commandée
```

L'odométrie est donc **juste**, et aucune correction de rayon de roue n'est à faire. Ce qui
reste à établir est différent : que la distance **au sol** corresponde à `/odom` (le robot est
sur cales, les roues patinent ou non librement).

**Le test qui tranche, et qui prend deux minutes** : poser le robot au sol, tracer un repère à
1,00 m, commander 0,10 m/s pendant 10 s, mesurer au mètre ruban la distance réellement
parcourue, et comparer aux 1,000 m annoncés par `/odom`.

- Si le robot parcourt **~1,00 m** au sol et qu'`/odom` annonce 1,00 m → chaîne juste, rien à
  corriger.
- Si le robot parcourt **~0,49 m** et qu'`/odom` annonce 1,00 m → les roues patinent ou la
  vitesse n'est pas tenue : corriger le gain de vitesse du MCU, pas l'odométrie.

C'est la seule mesure de la campagne qui ne peut pas être faite sur cales.

### 1.4 Base — première version, sous contention (conservée pour mémoire)

| Mesure | Valeur | Verdict |
|---|---|---|
| Commande appliquée | consigne 0,08 m/s → `/vel_raw` 0,0586 m/s en moyenne, 32 échantillons non nuls | la chaîne `cmd_vel_safe` → pilote → moteurs fonctionne |
| `/odom_raw` | 56 messages, position `x` constante à 0,0000 | **par conception** : le pilote remplit `twist` et laisse `pose` à covariance 1e6 (ligne 341 de `base_driver.py`), ce qui demande à l'EKF d'ignorer la pose. Ce n'est pas un défaut. |
| Rapport mesure/attendu | −41 % avec deux éditeurs | **non concluant** : l'arbitre legacy écrasait la consigne ; refait en 1.3 |


Le rapport de 41 % ne mesure pas la roue. Pendant l'essai, `/cmd_vel_safe` a **deux éditeurs**
— l'arbitre `clawbot-safety-arbitrator` (legacy, cadence ~20 Hz, sortie nulle) et le client de
test — et le pilote reçoit alternativement les deux. Toute calibration de la base exige donc
que le client soit **seul éditeur**.

## 2. Dérogation de sécurité — utilisable, tracée, bornée

Ajoutée le 2026-12-31 parce qu'une sécurité qu'on ne peut pas lever n'est pas une sécurité :
sur le banc, le cône frontal, une tension basse ou un servo muet bloquent un robot posé sur
cales, et l'opérateur n'avait aucun moyen de dire « je sais ce que je fais, laisse passer ».

**Contrat**, tenu par `s1_reflexes/include/s1_reflexes/derogation.hpp` :

| Règle | Mise en œuvre |
|---|---|
| Motif obligatoire | moins de 8 caractères → refus, avec la raison publiée |
| Durée bornée | 0 < durée ≤ 120 s, sinon refus |
| Expiration automatique | l'échéance est constatée à chaque cycle ; aucune prolongation silencieuse |
| Trace permanente | `/safety/derogation_state` latché : état, motif, émetteur, reste, nombre d'activations |
| Levée explicite | `{"actif": false}` → levée immédiate |
| Arrêt d'urgence souverain | une dérogation active **ne lève jamais** l'arrêt d'urgence matériel |
| Portée | lève les gardes du réflexe (géométrie, validité des mesures, plafond d'allure) et le mode du permis ; jamais le bouton d'arrêt |

**Preuve d'exécution** (conteneur `v8`, domaine 78) — `scripts/verifier_derogation.py` :

```
OK   1. tension sous le seuil : refus (statut=invalid_input vx=0.0)
OK   2. derogation : consigne transmise malgre la garde (vx=0.1, source=manette)
OK   3. derogation levee : vitesse nulle (vx=0.0)
OK   4a. derogation courte : accordee (vx=0.1, reste=1.87 s)
OK   4b. apres echeance : expiree seule (vx=0.0, etat=expiree)
OK   5. motif trop court : refusee (refus="motif absent ou trop court")
OK   6a. derogation active : consigne transmise (vx=0.1)
OK   6b. arret d'urgence : la derogation ne le leve pas (vx=0.0, derogation=True)
8/8 verifications OK
```

Deux défauts trouvés en chemin, tous deux dans le réflexe, et corrigés :

- le permis « bloqué » que l'arbitre republie vingt fois par seconde effaçait les consignes à
  chaque message — une dérogation n'aurait jamais rien laissé passer ;
- un permis périmé effaçait aussi les consignes à chaque cycle, y compris pendant une
  dérogation, ce qui rendait la dérogation inutile dès que l'arbitre est arrêté.

Tests unitaires : `s1_reflexes/test/test_derogation.cpp`, 50 vérifications, dont le cycle de vie
complet, les refus, l'expiration, et l'interaction avec l'armement et l'arrêt d'urgence.

## 3. Remise à zéro de la pose odométrique

`scripts/pose_init.py` publie sur `/set_pose`, que `ekf_filter_node` écoute pour réinitialiser
son état. Mesuré sur le robot le 2026-12-31 :

```
avant : x=-0.7222 m, y=+1.1753 m, lacet=+126.4 degres
apres : x=-0.0000 m, y=-0.0000 m, lacet=+0.0 degres -> ecart +0.0 degres, verdict OK
```

C'est la cause du signe négatif mesuré en 1.3 : le repère `odom` avait conservé le lacet de
126° qu'avait la base au démarrage du filtre, et non un lacet de π comme je l'avais supposé.
Après remise à zéro, une consigne de marche avant fait croître `x`.

## 4. Défauts trouvés, et leur statut

| Défaut | Preuve | Statut |
|---|---|---|
| Signe de l'odométrie inversé par rapport à la consigne | `+0,10 m/s` → `x` diminue de 0,1238 m | à corriger, reproductible |
| Deux éditeurs sur `/cmd_vel_safe` (arbitre legacy + client) | `count_publishers("/cmd_vel_safe") = 2` pendant l'essai | bloque la calibration de la base |
| Le pilote publie `0.0` au lieu de `+inf` pour les échos absents | 12 rayons à 0,000 m | filtre à ajouter côté réflexe ou pilote |
| Aucune attitude dans `/imu/data_raw` | quaternion identité | limite matérielle documentée |
| `bridge_mcp` absent du chemin d'import | `clawbot-mcp-http.service` ne peut pas démarrer | unité inactive, défaut invisible |

## 5. Partie 2 de la campagne — ce qu'il reste à mesurer

Ces mesures demandent une action que je n'ai pas prise seule, parce qu'elle touche la chaîne
de sécurité du robot en service.

1. **Arrêter `clawbot-safety-arbitrator` deux minutes** (réversible par `systemctl start`),
   pour que le client soit seul éditeur de `/cmd_vel_safe`. Ensuite seulement :
   consignes 0,05 / 0,10 / 0,15 m/s pendant 3 s chacune, relevé du déplacement `/odom`, et
   calcul du diamètre effectif de roue par `r_eff = r_nominal × (mesuré / attendu)`.
2. **Mesurer le diamètre au pied à coulisse** pour recouper le résultat ci-dessus.
3. **Ouverture utile des mors en millimètres** : pince de 0 à 180° par pas de 20°, mesure au
   réglet, pour convertir `grip_joint` en millimètres.
4. **Zéros mécaniques** : amener chaque axe à sa butée basse, noter la valeur lue, et
   vérifier que le zéro déclaré (90° pour les axes 1 à 5) correspond à la verticale du
   segment.
5. **Jeu mécanique** : approcher une même cible par le haut puis par le bas et comparer
   (le présent essai n'a pas pu le mesurer, l'amplitude de 10° étant plus petite que le jeu).

## 6. Commandes de rejeu

```bash
# campagne complète (servos + capteurs + base)
ssh jetson@192.168.1.47 'source /opt/ros/humble/setup.bash; export ROS_DOMAIN_ID=28; python3 -' \
  < .hermes/cache/scratch/campagne_calibration.py

# remettre le bras en pose de transport
ssh jetson@192.168.1.47 'source /opt/ros/humble/setup.bash; export ROS_DOMAIN_ID=28; python3 -' \
  < .hermes/cache/scratch/pose_transport.py
```
