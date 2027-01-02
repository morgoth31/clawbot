# Bloc 3 — pourquoi 9 essais sur 10 n'avaient aucune mesure (P5-08)

Date de l'analyse : `date` au moment de l'écriture, voir l'en-tête du fichier dans le commit.

## Ce qui a été mesuré le 2027-01-02 à 04 h 06

`tests/frontiere/p508/p508.json` : essai 1 avec balle, `servo6 = 95` aux trois instants ;
essais 2 à 10, tous `{"tenu": false, "motif": "balle absente ou qui roule"}` et **aucune clé
`servo6`**. Le motif est rendu par un seul chemin de code :

    robot, avant = sc.pose(sc.ROBOT), self.attendre_immobile(nom) if balle else None
    if balle and (robot is None or avant is None):
        return {"tenu": False, "motif": "balle absente ou qui roule"}

Autrement dit : la balle n'a jamais été vue **immobile** (1 mm entre deux lectures pendant 8 s),
donc l'essai s'arrête **avant** la fermeture — et l'angle du servo 6 n'est relevé qu'après la
fermeture. L'absence de mesure n'est pas un défaut de la sonde d'angles : c'est l'étape
précédente qui n'a pas eu lieu.

## La cause, prouvée par le journal de Gazebo

`grep -in balle tests/frontiere/p508/sim.log` :

    273: Entity named [balle] already exists and [allow_renaming] is false. Entity not spawned.
    276: Entity named [balle] already exists and [allow_renaming] is false. Entity not spawned.
    ... (9 occurrences au total, lignes 273 à 299)

`scripts/frontiere/p508_prise.py` créait **le même nom `balle`** à chaque essai, sans jamais
retirer le modèle précédent. La première création réussit ; les neuf suivantes sont **refusées
par Gazebo** (nom déjà pris, renommage interdit). Le lecteur de pose relit donc la **première**
balle — celle que le bras vient de saisir, de lever puis de relâcher : elle roule ou reste
accrochée au-dessus de la table, ne satisfait jamais « immobile à 1 mm », et l'essai s'arrête.

Le scénario de référence, `clawbot_sim/scripts/scenario_pince.py`, ne tombe pas dans ce piège :
il nomme chaque balle `balle_<i>` et appelle `retirer(...)` après chaque essai.

## Correction appliquée (avant toute nouvelle série)

`scripts/frontiere/p508_prise.py` :

- un nom **neuf par essai** (`balle_1` … `balle_10`), puis `sc.retirer(nom)` ;
- la mesure du servo 6 n'est rendue que si le dernier message `/arm/servo_angles` a **moins de
  1,5 s** — un angle périmé ne peut plus passer pour la mesure de l'instant demandé.

La série de 20 essais (10 avec balle, 10 à vide) est rejouée après cette correction ; aucun
seuil n'est proposé avant d'avoir la série complète.
