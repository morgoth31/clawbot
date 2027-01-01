# Preuves — exploration autonome avec S1, simulation, 2027-01-01

Banc de simulation, conteneur `clawbot/lab-desktop:humble-carto`, ROS 2 Humble, Gazebo
Fortress, domaine 30, `ROS_LOCALHOST_ONLY=1`, un seul serveur Gazebo à la fois.
Monde `piece.sdf`, pose initiale `transport`, bras en transport, jeton de simulation déjà en
place, réflexe S1 **actif** (défaut de `sim.launch.py`), commit `40f7d9c`.

## Verdict : critère **non atteint** — 4 essais conformes sur 5

| Essai | Verdict | Couverture | Chemin | Refus S1 | Contacts | Retour |
|---|---|---|---|---|---|---|
| 1 | CONFORME | 97,7 % | 3,72 m | 0 | 0 | atteint, écart 0,103 m / −15,0° |
| 2 | CONFORME | 97,3 % | 3,81 m | 0 | 0 | atteint, écart 0,118 m / −16,9° |
| 3 | CONFORME | 97,2 % | 4,04 m | 0 | 0 | atteint, écart 0,117 m / −14,6° |
| 4 | CONFORME | 96,9 % | 4,48 m | 0 | 0 | atteint, écart 0,114 m / −17,4° |
| 5 | **NON CONFORME** | 10,1 % | 0,00 m | 0 | 0 | jamais parti |

Le critère demandé était **5 essais sur 5**. Il n'est pas atteint : l'essai 5 est un échec, et
la règle de campagne s'arrête au premier échec, avec les données.

## Ce qui s'est passé à l'essai 5

Le robot n'a pas bougé et la carte est restée presque vide (3,50 m² libres contre 34,65 m² de
surface libre réelle). Deux nœuds Python sont morts au démarrage, sur la **même** erreur
interne à `rclpy` :

    rclpy/executors.py:400  _take_subscription
    msg_info = sub.handle.take_message(sub.msg_type, sub.raw)
    RuntimeError: Unable to convert call argument to Python object

Les deux nœuds touchés sont `/perception_balle` et `/safety_arbitrator` — deux nœuds que rien ne
relie dans mon code. L'erreur se produit à la **désérialisation** d'un message, pas dans un
raisonnement métier.

**Classement : défaut d'infrastructure du banc, pas du robot.** L'essai 5 est le premier lancé
juste après la destruction du conteneur de l'essai 4 ; les autres essais, eux, ne présentent
aucune occurrence de cette erreur (0, 0, 0, 0, 2). La même image, le même monde, les mêmes
seuils ont produit quatre essais conformes. Aucune relance n'a été faite : relancer pour obtenir
un vert serait exactement ce que la consigne interdit.

## Ce que les quatre essais conformes démontrent

- `explore_lite` a produit des objectifs, Nav2 les a exécutés, et le robot a parcouru 3,7 à
  4,5 m **sans un seul refus du réflexe** : 890 à 1391 décisions `allowed`, zéro
  `invalid_input`, zéro `blocked`.
- Le permis est resté `autonomous` pendant tout l'essai, et `base_speed_zero` a alterné selon
  la mesure d'odométrie, jamais selon la consigne.
- Aucun contact : les journaux de Gazebo et de la pile ne contiennent aucune occurrence de
  collision.
- Retour à l'origine demandé après l'exploration : atteint, avec un écart de **10,3 à 11,8 cm**
  en odométrie et de **−14,6 à −17,4°** en lacet. C'est la dérive de `map -> odom` sur un aller simple,
  et elle est cohérente avec un SLAM qui n'a pas bouclé de fermeture de boucle.

## La mesure de couverture, et sa faiblesse

La surface libre de référence est **calculée**, pas constatée : intérieur entre murs
5,90 × 5,90 m (murs de 0,10 m posés à ±3,00 m), moins l'obstacle 0,40 × 0,40 m, soit
**34,65 m²**. La couverture est la surface libre de la carte divisée par cette valeur.

**Il faut le dire clairement : dans une pièce de 6 × 6 m avec un lidar de 8 m, un seul scan
cartographie presque toute la pièce.** Le robot démarre au centre et voit les quatre murs.
La couverture est donc élevée dès la première seconde, et cet indice ne mesure pas
l'exploration. Ce que la série mesure réellement, c'est que la chaîne complète — frontières,
objectifs, Nav2, réflexe, base — fonctionne et s'arrête proprement. Un critère d'exploration
honnête demanderait un monde où le lidar ne voit pas tout, ou un rayon réduit.

## Fichiers

Chaque dossier `essai-N/` porte `mesure.json` (trace d'odométrie à 1 Hz, consignes, décisions
S1, état de sûreté, permis, minimum de scan, statistiques de carte, éditeurs de `/tf`),
`carte.png` et `carte.pgm` (carte finale, 4 px par cellule). `bilan.json` porte le verdict du
juge et ses seuils.

Éditeurs de `/tf` relevés pendant les essais : `/robot_state_publisher`, `/slam_toolbox`,
`/tf_odom`. Une seule source pour `map -> odom`, donc : le SLAM, et personne d'autre.
