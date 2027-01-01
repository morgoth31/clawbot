> **PÉRIMÉ — section retirée d'`AGENTS.md` le 2027-01-01 (commit `11afc64`).**
> Elle décrivait la première tâche du projet, l'étape 0 « dégeler ». Cette étape est
> terminée pour l'essentiel (`clawbot` existe, la simulation démarre et se déplace) ; ce qui
> reste ouvert est suivi dans [`../PLAN.md`](../PLAN.md), étape 0.
> Conservée telle quelle pour l'historique : ne pas l'exécuter.

## 6. Première tâche : étape 0

1. Sauvegarde toutes les branches locales du serveur et du Jetson sous `archive-v2`. Avant publication sur un dépôt public, vérifie l’absence de secrets, données personnelles et configurations privées ; conserve les archives sensibles hors du dépôt public.
2. Pars de `89addf8`. Fusionne L10 (`6798b93`, puis `c86d27f` et `af2a284` s'ils existent). Ne fusionne pas M1/M2 ni L17.
3. Compile et teste dans la sandbox. Publie le résultat sur `main`.
4. Déplace les paquets Yahboom et `pkg_*` dans la branche `archive`. Garde `yahboomcar_description`.
5. Ferme les 17 tickets listés au §11 de la spécification.
6. Crée la commande `clawbot` avec `sim` et `test`.
7. Vérifie les 8 défauts du §4 dans la candidate et indique lesquels existent encore.

**Fini quand** un clone neuf de GitHub compile, `clawbot test` retourne 0, et `clawbot sim` démarre puis réalise un déplacement virtuel mesuré suivi d’un arrêt.

**Reprise sur 6b472be :** ne refais pas l’archivage ni la fusion déjà effectués. Corrige d’abord les quatre échecs hérités (sans supprimer les tests fonctionnels) et rétablis la base virtuelle. Vérifie le backend cinématique déjà éprouvé et les dépendances Fortress. Ensuite seulement, passe au premier réflexe C++ : obstacle devant, recul contrôlé dans une direction observée libre. Une notification tardive ne constitue pas un nouveau travail.
