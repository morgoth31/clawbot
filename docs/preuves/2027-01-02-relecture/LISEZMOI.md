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
