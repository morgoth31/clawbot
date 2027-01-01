# Preuves — campagne SIL du 2027-01-01

Ce dossier contient les **résumés** exploitables de trois campagnes exécutées le
2027-01-01 : séries de déplacement simulé, 30 démarrages, diagnostic de pince, et un
relevé du robot en lecture seule. Rien d'autre : ni `sim.log`, ni rosbag, ni journal de
conteneur. Le dossier entier pèse moins de 500 ko.

Les archives complètes sont sur la station d'essai, dans `/home/omar/ws-sim/.campagne/`
(non versionnées, `.gitignore`), et disparaîtront avec la machine. Les fichiers ci-dessous
sont ce qui reste pour vérifier les chiffres du rapport et du plan.

Toutes les données proviennent d'un **banc de simulation SIL** (Gazebo Fortress dans un
conteneur, ROS 2 Humble, domaine 30), sauf la section `robot/`, qui vient du **robot réel**
en lecture seule. Aucun chiffre de ce dossier n'a été obtenu sur le robot autrement que
par une lecture d'état.

## Ce que chaque fichier est, et la commande qui l'a produit

Répertoire de travail des commandes : `/home/omar/ws-sim/.campagne/` (noté `$C` ci-dessous).

| Fichier | Contenu | Commande |
|---|---|---|
| `contexte.json` | contexte de la campagne : date, commit, branche, image et son `sha256`, versions `libignition-*`, GPU, charge machine. La liste des conteneurs de l'hôte a été retirée. | `jq '{date,commit,branche,fichiers_modifies,image,image_id,paquets,gpu,charge}' $C/contexte-153636/contexte.json` |
| `series/<série>/serie.txt` | en-tête de la série (`serie=`, `n=`, `mode=`, `arguments=`, `commit=`), puis une ligne par essai avec son code de sortie et son heure. | copie de `$C/<série>/serie.txt` |
| `series/<série>/essai-NN.json` | verdict et mesure d'un essai : demande, goal rendu par l'exécutif, odométrie avant/après, mesure, et **décompte** des statuts du réflexe. | `jq '{demande,goal,odom_depart,odom_arrivee,mesure,reflexe:(.reflexe\|group_by(.status)\|map({(.[0].status):length})\|add)}' $C/<série>/essai-NN/scenario.json` |
| `series/<série>/essai-NN-meta.json` | conditions d'exécution de l'essai : durée, monde, backend, réflexe actif, arguments passés au harnais, partition Gazebo, charge avant/après. | copie de `$C/<série>/essai-NN/meta.json` |
| `demarrages/entete.txt` | en-tête des 30 démarrages : horodatage, commit, image, réseau, charge, accessibilité du robot. | copie de `$C/20270101T173336/entete.txt` |
| `demarrages/verdicts.json` | les 30 verdicts de démarrage, réduits à `essai`, `statut`, `motif`, `monde`, `sondes`. | `jq -s 'to_entries\|map({essai:(.key+1), statut:.value.statut, motif:.value.motif, monde:.value.monde, sondes:.value.sondes})' $C/20270101T173336/essai-*/verdict.json` |
| `pince/diag-0N.json` | motif d'échec de la trajectoire de pince, tel que rendu par le harnais. | copie de `$C/pince-diag-0N/essai-01/preparation.json` |
| `pince/diag-0N-meta.json` | conditions de l'essai de diagnostic correspondant. | copie de `$C/pince-diag-0N/essai-01/meta.json` |
| `robot/releve-lecture-seule.txt` | trois relevés `ssh` sur le robot : unités actives, éditeurs et abonnés des topics de sûreté, version déployée. | les commandes sont écrites dans le fichier, avec leur sortie brute. |

## Séries présentes

| Série | Consigne | Essais | Ce qu'elle prouve |
|---|---|---|---|
| `ref-01` | `--dx 0.30` | 10 | référence de translation avant |
| `prec-01` | `--dx 1.00` | 10 | l'écart ne dépend pas de la distance |
| `dir-recul-01` | `--dx -0.30` | 3 | translation arrière |
| `dir-gauche-01` | `--dy 0.30` | 3 | translation latérale gauche |
| `dir-droite-01` | `--dy -0.30` | 3 | translation latérale droite |
| `factice-01` | `--dx 1.00`, backend factice | 5 | comparaison SIL / factice |
| `dir-tourneG-01` | `--dyaw 1.57` | 1 | **échec** de la rotation pilotée par goal |
| `fix-tourne-01` | `--dyaw 1.57`, S1 armé | 1 | **ÉCARTÉ — ne pas citer comme mesure.** Essai invalide : j'avais inversé la matrice `imu_vers_base`, le réflexe a refusé les 86 cycles. Aucun chiffre de ce dossier ne vaut résultat |

`dir-tourneD-01` (rotation dans l'autre sens) n'a **pas été lancée** : la campagne
s'arrête au premier échec. Aucun fichier, donc.

## Ce qui n'est pas ici, et pourquoi

- **`sim.log` de chaque essai** (20 ko à 200 ko par essai) : volumineux, et sans valeur
  ajoutée par rapport aux JSON ci-dessus.
- **L'instantané du `scenario.json` complet** : le tableau `reflexe` contient un
  enregistrement par cycle de décision (jusqu'à 1 000 lignes). Seul le décompte par statut
  est conservé.
- **La mesure B.7 de rotation à vitesse constante** (0,1 / 0,3 / 1,0 rad/s) : la sonde
  `sonde_b7b8.py` a bien produit des JSON, mais les deux premiers essais sont entachés
  d'un défaut de mesure (lacets divisés par le temps mural au lieu de l'horodatage des
  messages) et le troisième a été interrompu : `b78-final.log` s'arrête au milieu du JSON.
  Les valeurs citées dans le plan (`journal`, commit `11afc64`) viennent de la passe
  corrigée, **dont le JSON n'a pas été conservé**. C'est un défaut de tenue de preuve, noté
  comme tel dans `PLAN.md`.
- **Les JSON de la pince sur 10 essais** (`0/10` puis `7/10` d'échecs) : seuls les deux
  essais de diagnostic sont conservés, parce qu'ils portent le motif `6/-4` qui a servi au
  diagnostic.
