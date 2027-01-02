# Relecture du 2 janvier 2027 — trois bancs corrigés

Mesures faites sur le banc séparé de Claude (Gazebo sans carte graphique, chaîne gardée du bras),
pas dans l'image de la station. À rejouer.

| Constat | Cause | Correction |
|---|---|---|
| `tenu` 0 sur 10 | `p508_prise.py` : la boucle écrasait `nom`, le script relisait un objet « levee » | boucle renommée ; une pose illisible rend `null`, pas « perdue » |
| `PINCE_DANS_LE_SUPPORT` à vide | point visé à 0,064 m dans le monde, sous la table (0,12 m) | point de la balle posée, en repère monde |
| But 8 à 0,312 m | (1,2 ; 0,5) est à 4,8 cm de la boîte, pour un robot de 22 cm de rayon | but remplacé par (1,6 ; 0,1), contrôle des distances avant la série |
| `GOAL_LEASE_HELD` | le banc effaçait `/var/lib/clawbot/goal_lease.json`, la simulation écrit `/tmp/clawbot_sim_bail.json` | bon chemin |

Vingt essais corrigés (`p508-vingt-essais.json`) : balle tenue 9 fois sur 10, servo 6 de 94 à 96 ;
à vide, 108 puis 109, dix fois sur dix.

**L'angle seul ne prouve pas la prise.** Essai 8 : la balle est éjectée et reste sur la table, mais
l'angle reste à 95, car `pince_controller` se fige au premier contact (« Holding position due to
state tolerance violation »). Balle retirée après la levée, 3 essais : 95 pendant 3 s, puis 109
après une nouvelle demande de fermeture. Mais sur 3 balles gardées, cette nouvelle demande en a
fait tomber une, placée à 4 cm de l'axe, et l'angle est resté à 96.

## Pince simulée qui continue de serrer

`servos_simules` garde sa consigne 0,04 rad au-delà de la position mesurée : la pince pousse sans
atteindre la tolérance qui la figeait. Mesuré : balle tenue 10 fois sur 10 (`pince-qui-pousse.txt`) ;
balle retirée après la levée, l'angle passe seul de 96-97 à 109, 2 fois sur 2. La série à vide avec
cette pince n'a pas été menée au bout ici.

## HIL à blanc

Essai entre deux espaces réseau séparés (sans Docker), jeton factice, caméras ralenties et seuils de
cadence abaissés sur ce banc seulement : la simulation n'y tourne qu'à 0,35 du temps réel. À rejouer
sur la station avec les vrais seuils.

| Mesure | Résultat |
|---|---|
| Aller-retour réseau | médiane 3,7 ms, 99e centile 14,9 ms, 0 perte sur 2325 |
| Avances, rotations, gestes du bras | 3/3, 2/3, 6/6 ; une rotation arrêtée par `ODOM_UNAVAILABLE` |
| Réseau coupé en plein trajet | base arrêtée 3 fois sur 3, en 0,18 à 0,28 s |
| Même essai **sans** `mcu_simule` | la base roule encore 10 s après, 57 cm parcourus |

La dernière ligne prouve que la coupure des moteurs est nécessaire, et que la mesure sait échouer.

## Autres défauts corrigés

- `nav-s1.sh` lançait un second `skill_server` : deux réponses à chaque but.
- Côté robot, le lancement exigeait `ign`, absent de l'image HIL. Il ne produit plus que l'URDF.
- `hil-blanc.sh` n'armait jamais, mesurait l'arrêt 8 s trop tard et rendait toujours « réussi ».
