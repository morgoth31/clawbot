# HW-SLAM-002 — qualité géométrique de la carte 2D (G1, G2, G3)

| Champ | Valeur |
|---|---|
| Prompt | SLAM-M01 (§4) |
| Exigences vérifiées | *(aucune : la présente procédure mesure les critères avant qu'une exigence ne soit créée. À créer après accord de l'opérateur.)* |
| Version déployée | *(à remplir : tag `prod-…` du correctif retenu)* |
| Date, lieu | *(à remplir)* |
| Opérateur présent | *(à remplir — nom et heure de confirmation)* |
| Exécution | Hermes par MCP (missions et skills) ; étapes « OP » par l'opérateur |

**Statut de ce document : brouillon.** Les critères du §5 doivent être acceptés par l'opérateur
**avant** la séance. Le correctif du §3 est laissé ouvert : au 2026-11-23, la règle d'arrêt a été
atteinte sur H5 (deux expériences non concluantes) et **aucun correctif n'est retenu**. Cette
procédure ne se déclenche donc qu'après décision de l'opérateur sur la suite.

## 1. Préconditions

- [ ] Robot **au sol**, zone dégagée, personne dans la zone sauf l'opérateur
- [ ] Opérateur à portée de l'arrêt d'urgence ; `stop_robot` testé une fois au début
- [ ] Bras au repos dans la pose validée `[90, 180, 0, 0, 90, 149]` (contrôlé sur `/arm/servo_angles`)
- [ ] Tension batterie ≥ seuil ; disque libre ≥ 5 Go pour les cartes et le bag
- [ ] **Marque au sol** au point de départ (ruban ou craie), et **3 murs mesurés au mètre ruban**
- [ ] `clawbot-slam` reparti sur une carte vide (`systemctl restart`, puis `/map` vide vérifiée)

## 2. Matériel et vérités terrain

| Grandeur | Comment | Incertitude |
|---|---|---|
| Longueur des 3 murs | mètre ruban, entre les mêmes extrémités que celles notées dans `murs_reference.json` | ±1 cm |
| Position de départ | marque au sol, centre de la base | ±2 cm |
| Cap de départ | repère tracé sur la marque (axe du robot) | ±2° |

Les trois murs doivent être choisis **une fois** et notés dans le repère de la carte de référence
(`outils/murs_choisis.json`), avant la séance : sans cela, G2 n'a pas de référence.

## 3. Étapes

| # | Qui | Action (outil MCP ou geste) | Mesure relevée | Critère | Résultat |
|---|---|---|---|---|---|
| 1 | Hermes | relever la pose de départ (`scripts/pose_map.py --label depart`) | x, y, lacet | — | ☐ |
| 2 | OP | rouler **en boucle** 3 à 5 min, en revenant **sur la marque** | durée | — | ☐ |
| 3 | Hermes | relevée la pose d'arrivée (`--label retour`) | x, y, lacet | G3 | ☐ |
| 4 | Hermes | sauvegarder la carte (service `SaveMap`), vérifier les fichiers | `.pgm` + `.yaml` | fichiers écrits | ☐ |
| 5 | Hermes | `mesure_murs.py` sur le bag du parcours | G1 par mur et par tranche | G1 | ☐ |
| 6 | Hermes | longueurs des murs sur la carte | G2 | G2 | ☐ |
| 7 | OP | refaire l'étape 2 (seconde cartographie, mêmes réglages) | — | — | ☐ |
| 8 | Hermes | répéter 4–6 | G1, G2, G3 | — | ☐ |
| 9 | — | changer **un** paramètre (le correctif retenu), puis refaire 1–8 deux fois | — | — | ☐ |

Total : **deux cartographies avec les réglages actuels, deux avec le correctif**, même parcours,
même marque. Le geste demandé à l'opérateur est **un seul parcours long et libre**, pas une
série de gestes calibrés.

## 4. Incidents

*(arrêts d'urgence, cartes non sauvegardées, `/pose` muet, reprises : heure, code, décision)*

## 5. Critères d'acceptation — **à accepter par l'opérateur avant la séance**

| Indicateur | Définition | Critère |
|---|---|---|
| G1 | écart-type perpendiculaire des impacts autour de la droite du mur, sur les scans et les poses, `gate` **à figer** (6 cm proposé) | ≤ 3 cm, sur les 3 murs, médiane de 2 cartographies |
| G2 | longueur du mur sur la carte contre mètre ruban | ≤ 2 % |
| G3 | écart de pose entre départ et retour sur la marque | ≤ 10 cm et ≤ 3° |
| secondaire | cellules occupées isolées | publié, sans seuil d'acceptation |

**Le `gate` de G1 doit être figé avant la séance** : le §13.4 du dossier montre que G1 varie de
1,30 à 4,16 cm à l'arrêt selon ce seuil. Sans `gate` fixé, le critère « ≤ 3 cm » n'est pas
mesurable.

## 6. Pièces jointes

- cartes `.pgm`/`.yaml` des 4 cartographies, avec leurs md5 ;
- `murs_reference.json` et les JSON de `mesure_murs.py` ;
- bag du parcours de chaque cartographie (ou son md5 s'il est trop volumineux) ;
- sortie de `pose_map.py` pour départ et retour.

## 7. Verdict

Une seule des deux lignes, sans autre texte sur la ligne (elle est lue par `trace_check.py`) :

Verdict : CONFORME
Verdict : NON CONFORME

Signé : *(opérateur)*, *(date)* — rédigé par Hermes
