# Bloc 2 repris — `navigate_to` par S1 (2027-01-02, 10 h 20 → 10 h 27)

Heures prises avec `date` au moment des faits (voir `.nuit/navs1.log`, horodaté par `date`).

## Ce qui a été corrigé avant la mesure

1. `commande_nav` portait déjà l'environnement de rendu GPU (commit e3255dc) ; le banc
   `scripts/frontiere/nav-s1b.sh` le reprend **à l'identique** (mêmes `-e` et `--gpus all`)
   pour que la mesure porte sur ce lancement-là, pas sur un autre conteneur.
2. `preparer_transport_sim.py` mesure désormais 10 s de **RTF** (dérive de `/clock`) et les
   cadences **réelles** de `/scan` et `/odom` **avant** d'appeler `complete_pbit`. Sous
   RTF 0,85 ou sous 8 Hz, il sort en erreur avec les valeurs, sans armer.
3. Le même script nomme le refus : `muet : service absent`, `muet : aucune reponse en 10 s`,
   `refuse : <message du service>`. Le refus du PBIT sort en code 3.
4. `nav-s1.sh` relance la **simulation** après un refus du PBIT (le défaut est verrouillé) :
   trois tentatives au plus.

## Preuve du rendu, par le RTF

Ligne de commande réellement lancée (`tests/frontiere/nav-s1/ign-cmdline-1.txt`) :

    ign gazebo -s -r -v 2 --headless-rendering /ws/.nuit/i/.../worlds/piece.sdf

Mesure de la préparation (`flux-1.json`, écrite par la préparation elle-même) :

    {"rtf": 0.923, "scan_hz": 9.3, "odom_hz": 27.6, "fenetre_s": 10.0}

La préparation a donc été acceptée : `base_armee: true`, pose mesurée = pose demandée
`[90,180,0,0,90,149]`, `"ok": true`.

## Les 17 essais

| Essai | But demandé | Issue | Écart mesuré (Gazebo) |
|---|---|---|---|
| 1 | (0,8 ; 0,0 ; 0,0) | SUCCEEDED | 0,097 m / 0,075 rad |
| 2 | (0,6 ; −0,9 ; −1,57) | SUCCEEDED | 0,098 m / 0,148 rad |
| 3 | (0,6 ; 0,9 ; 1,57) | SUCCEEDED | 0,082 m / 0,139 rad |
| 4 | (0,0 ; 1,0 ; 1,57) | SUCCEEDED | 0,100 m / 0,150 rad |
| 5 | (−0,8 ; 0,0 ; 3,14) | SUCCEEDED | 0,083 m / 0,153 rad |
| 6 | (−0,6 ; −0,9 ; −1,57) | SUCCEEDED | 0,059 m / 0,155 rad |
| 7 | (0,0 ; −1,0 ; −1,57) | SUCCEEDED | 0,071 m / 0,153 rad |
| 8 | (1,2 ; 0,5 ; 0,5) | **FAILED `EFFECT_NOT_VERIFIED`** | **0,312 m** / 0,180 rad |
| 9 | (1,2 ; −0,5 ; −0,5) | SUCCEEDED | 0,127 m / 0,133 rad |
| 10 | (0,3 ; 0,3 ; 0,0) | SUCCEEDED | 0,104 m / 0,147 rad |

Annulations : 3 sur 3, `navigation annulée` (outcome 2).
Arrêts d'urgence : 3 sur 3, `arrêt de sûreté` (outcome 1).
But hors de la pièce : refusé, mais avec `ESTOP_LATCHED` — voir ci-dessous.

## Verdict

**Critère « 15 cm du but demandé, 10 sur 10 » NON atteint : 9 buts sur 10.**

- L'échec est classé, pas rejoué : le but 8 a duré 56,4 s (contre 6 à 18 s pour les autres) et
  s'est terminé par `EFFECT_NOT_VERIFIED` — « Nav2 annonce l'arrivée, mesure à 0,37 m et 8° du
  but demandé ». La cause n'est pas nommée : deux hypothèses restent ouvertes (arrêt de
  récupération de Nav2 dans l'angle, ou dérive `map -> odom`), et aucune n'est prouvée.
- Les neuf autres buts tiennent entre 5,9 et 12,7 cm, avec un **biais systématique** d'environ
  10 cm : c'est exactement l'ordre de grandeur de la tolérance d'arrivée de Nav2, donc une
  partie du budget de 15 cm est consommée par la chaîne TF, pas par le skill. Aucune tolérance
  n'a été modifiée pour autant (interdit).
- Le but hors pièce est refusé pour une **mauvaise raison** : `ESTOP_LATCHED` parce que les trois
  arrêts d'urgence de la série ont laissé l'arrêt verrouillé ; il ne démontre donc pas le refus
  d'un but hors de la pièce. Le harnais doit faire ce cas **avant** les arrêts d'urgence (ou
  acquitter l'arrêt entre les deux). C'est une correction à faire, pas un résultat.
