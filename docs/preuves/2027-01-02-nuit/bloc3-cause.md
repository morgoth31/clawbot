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


## Série rejouée le 2 janvier, 10 h 52 → 11 h 03 (après correction)

Vingt essais, un nom de balle par essai (`tests/frontiere/p5082/p508.json`).

- **Avec balle : 10 essais sur 10 ont désormais les trois mesures** du servo 6 — la cause est
  donc bien celle décrite ci-dessus. Valeurs : après fermeture **94-95**, après levée
  **94-96**, deux secondes après **94-96** (stables).
- **`tenu` vaut 0 sur 10** : la balle n'est pas constatée levée de 3 cm, alors que les mors
  s'arrêtent à 95 au lieu de la consigne 109. Deux lectures possibles, non tranchées : les mors
  se referment sur la table (et non sur la balle), ou la balle est soulevée puis retombe avant
  la mesure. **Aucun seuil ne peut être proposé sans l'autre série.**
- **À vide : 10 essais sur 10 refusés avant la fermeture**, motif `PINCE_DANS_LE_SUPPORT`
  (précondition géométrique) — la série à vide ne fournit donc **aucune** mesure, et le
  contraste balle/vide qui fonde le seuil reste à obtenir. À instruire : la précondition juge
  la pince dans le support dès le premier essai à vide, après dix essais avec balle.

Conclusion du bloc 3 : la cause de l'absence de mesure est corrigée et prouvée (10/10
mesurées), mais la série n'est toujours pas exploitable — 0 prise constatée sur 10 et aucune
mesure à vide. Le tableau complet et le seuil restent à faire.
