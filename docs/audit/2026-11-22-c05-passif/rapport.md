# C05 — Passif de traçabilité révélé par `trace_check.py` 1.2.0

**Date :** 2026-11-22 · **Branche :** `fix/C05-passif-tracabilite` · **Mode :** DÉVELOPPEMENT

## Étape 0 — état des lieux

| Correctif | Fusionné dans `main` | Déployé |
|---|---|---|
| C01 | **oui** (`rel-C01` = `809fb44`) | non |
| C02 | **oui** (`rel-C02` = `f3b88e7`) | non |
| C03 | **oui** (`rel-C03` = `5c9b454`) | non |
| C04 | **oui** (`rel-C04` = `0fd42f3`) | non |
| P14b | **non** (`rel-P14` absent) | non |

Production : détachée sur `prod-20261122-p13` (= `1111bee`), `status` propre.
`main` = `229b247` (fusion C04). C03 étant fusionné, REQ-HEALTH-010 peut être traité.

## §4.3 — les tests non tracés : la prémisse du prompt est réfutée

Le prompt supposait que l'écart 467 / 464 venait du nouveau comptage. **Mesure sur le même
commit**, en comparant les listes de tests sans exigence :

| Comparaison (même arbre, même commit) | Ancien script | Nouveau script | Listes |
|---|---|---|---|
| `main` (`229b247`) | 467 non tracés | **467 non tracés** | **identiques** (0 en plus, 0 en moins) |
| `rel-C02` (`f3b88e7`) | 467 | **467** | identiques à `main` |
| `a955301` (P00, création de la base) | 486 | **486** | — |

Deux faits, mesurés :

1. **Le comptage n'explique rien.** À commit égal, les deux versions donnent le *même*
   nombre et la *même* liste de tests non tracés. Le total diffère (760 contre 745) parce que
   l'ancienne version ajoutait les tests gtest C++ — et ces 15 entrées ne sont pas comptées
   comme non tracées. L'hypothèse « les méthodes `Test*` et les `pytestmark` de module »
   est donc fausse.
2. **La valeur 464 n'a pas de provenance reproductible.** Aucun arbre commité ne la rend :
   P00 donne 486, `rel-C02` donne 467, `main` donne 467. Elle a été enregistrée depuis un
   état de travail transitoire, pas depuis un commit.

Entre P00 et `main`, 20 tests de `tests/test_regression.py` ont quitté le périmètre et un
test de `clawbot_sentinel` a été renommé : 486 − 20 + 1 = 467. Il n'y a donc **pas trois
nouveaux tests** à tracer — il n'y a rien à tracer.

**Conséquence sur les options :**

- **Option A (tracer les 3 tests)** : impossible, les trois n'existent pas.
- **Option B (recaler la base)** : le prompt la réserve au cas où « l'écart est entièrement
  dû au comptage ». C'est réfuté. Appliquer B ici serait recaler une base sur une valeur
  dont on vient d'établir qu'elle est fausse, sans que la règle du prompt le couvre.
- **Cas non prévu** : l'écart est dû à une **base erronée dès l'origine**. C'est une
  décision d'opérateur : soit on réécrit la base à 467 (ce qui revient à constater que le
  cliquet était faux depuis P00), soit on exige d'abord de tracer les 467 tests existants —
  un travail d'une autre ampleur.

Je n'ai ni relevé la base ni créé `requirements/baseline_log.yaml` ni écrit REQ-TEST-014 :
la porte du prompt conditionne REQ-TEST-014 à l'option B, qui ne s'applique pas.

## REQ-TEST-012 — fait

- `scripts/lint_count.py` : une seule implémentation du comptage (`compter`, `comparer`,
  `lire_plafond`), outil choisi à l'exécution (flake8 système, `python3 -m flake8`, ruff),
  absence d'outil = **échec** (code 2), pas un skip.
- `scripts/check.sh` : `run_lint` délègue entièrement à ce module ; le message et le code de
  sortie sont conservés.
- `tests/test_lint_ratchet.py`, 4 tests : dépôt réel contre le plafond ; capacité du
  comparateur à refuser un dépassement (`3 > 0`, `4 > 3`) ; comptage réel d'un fichier fautif
  dans un dossier temporaire ; absence d'outil = échec.

**Le test a servi immédiatement** : à sa première exécution il a échoué à 709 contre 708 —
c'était ma propre ligne `E741` dans `lint_count.py`. Corrigée, il est vert à 708. Le cliquet
s'est appliqué à son auteur.

## REQ-HEALTH-010 — non commencé

Le moniteur de santé est en C++ : `EndpointWatcher` (classe pure, horloge injectée), son
gtest, l'implémentation dans `health_monitor`, et un test Python `launch_testing` marqué qui
lance le binaire — `trace_check.py` ne lit que Python, sans ce dernier le marqueur serait
faux. C'est un travail à part entière ; il n'a pas été entamé plutôt que laissé à moitié.

## Ce qui reste

1. **Décision opérateur** sur la base des tests non tracés (467, valeur erronée depuis P00).
2. **REQ-HEALTH-010** : `EndpointWatcher` + gtest + `launch_testing` marqué, puis contrôle en
   production (`restart clawbot-skill-server`, `/clawbot/health` → `ERROR` puis `OK`).
3. Déploiement à faire après accord : C01 à C04 sont fusionnés et **jamais déployés** — la
   production est restée sur `prod-20261122-p13` pendant tout ce temps.

## Sécurité

Publication en domaine 28 : **non**. `/etc` et unités : **non touchés**. Arbre de production :
inchangé sur `prod-20261122-p13`. Arbres de mesure `/tmp/c05-*` supprimés.
