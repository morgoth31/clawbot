#!/usr/bin/env python3
"""Comptage des erreurs de lint du dépôt — une seule implémentation (C05, REQ-TEST-012).

`check.sh` et `tests/test_lint_ratchet.py` appellent tous deux ce module : deux
implémentations du comptage finiraient par diverger, et le cliquet ne mesurerait plus la
même chose que le test censé le vérifier.

Sortie : le nombre d'erreurs sur stdout, le détail sur stderr. Code 0 si le compte tient le
plafond de `requirements/.lint_baseline`, 1 s'il le dépasse, 2 si aucun outil n'est
disponible (jamais ignoré, cf. REQ-TEST-011).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

CIBLES = ("clawbot_*", "yolo_node", "tests", "scripts", "joy_teleop")
PLAFOND = Path("requirements/.lint_baseline")


class OutilAbsent(RuntimeError):
    """Aucun outil de lint utilisable : l'étape ne s'ignore pas."""


def _cibles(racine: Path) -> list[str]:
    """Reproduit l'expansion du shell : globs et noms simples, chemins relatifs."""
    retenues: list[str] = []
    for motif in CIBLES:
        if any(car in motif for car in "*?["):
            retenues.extend(sorted(p.name for p in racine.glob(motif) if p.is_dir()))
        elif (racine / motif).is_dir():
            retenues.append(motif)
    return retenues


def choisir_outil() -> tuple[list[str], str]:
    """Retourne (commande, nom). Lève OutilAbsent si rien n'est disponible."""
    if os.environ.get("CLAWBOT_LINT_SANS_OUTIL") == "1":
        raise OutilAbsent("injection de test : CLAWBOT_LINT_SANS_OUTIL=1")
    if shutil.which("flake8"):
        return (["flake8", "--count", "--max-line-length=120",
                 "--extend-ignore=E203,W503"], "flake8")
    if subprocess.run([sys.executable, "-m", "flake8", "--version"],
                      capture_output=True).returncode == 0:
        return ([sys.executable, "-m", "flake8", "--count", "--max-line-length=120",
                 "--extend-ignore=E203,W503"], "python3 -m flake8")
    if shutil.which("ruff"):
        return (["ruff", "check"], "ruff")
    raise OutilAbsent("ni flake8, ni ruff")


def compter(racine: Path) -> tuple[int, str, str]:
    """Retourne (nombre d'erreurs, nom de l'outil, sortie brute)."""
    commande, outil = choisir_outil()
    cibles = _cibles(racine)
    if not cibles:
        return (0, outil, "")
    if outil == "ruff":
        resultat = subprocess.run(commande + cibles, cwd=racine, capture_output=True, text=True)
        lignes = [ligne for ligne in resultat.stdout.splitlines()
                  if ligne and ligne[0] != " " and ":" in ligne]
        return (len(lignes), outil, resultat.stdout)
    resultat = subprocess.run(commande + cibles, cwd=racine, capture_output=True, text=True,
                              env=_environnement_sans_venv())
    brut = resultat.stdout or ""
    lignes = brut.strip().splitlines()
    dernier = lignes[-1] if lignes else "0"
    chiffres = "".join(car for car in dernier if car.isdigit())
    return (int(chiffres) if chiffres else 0, outil, brut)


def _environnement_sans_venv() -> dict:
    """flake8 doit être celui du système, pas celui d'un venv qui traîne."""
    env = dict(os.environ)
    for variable in ("VIRTUAL_ENV", "PYTHONHOME"):
        env.pop(variable, None)
    return env


def lire_plafond(racine: Path) -> int:
    fichier = racine / PLAFOND
    if not fichier.is_file():
        return 0
    chiffres = "".join(car for car in fichier.read_text(encoding="utf-8") if car.isdigit())
    return int(chiffres) if chiffres else 0


def comparer(nb: int, plafond: int) -> tuple[bool, str]:
    """Verdict du cliquet : (conforme, message). Jamais de tolérance implicite."""
    if nb <= plafond:
        return (True, f"lint : {nb} erreur(s), plafond {plafond}")
    return (False, f"ERREUR : {nb} erreurs de lint > plafond {plafond}. "
                   "Corriger les nouvelles erreurs, ne relevez pas le plafond.")


def main(argv: list[str] | None = None) -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--repo", default=".", help="racine du dépôt (défaut : .)")
    analyseur.add_argument("--compte-seul", action="store_true",
                           help="n'affiche que le nombre, sans verdict")
    arguments = analyseur.parse_args(argv)
    racine = Path(arguments.repo).resolve()
    try:
        nb, outil, brut = compter(racine)
    except OutilAbsent as erreur:
        print(f"ERREUR : aucun outil de lint disponible ({erreur}).", file=sys.stderr)
        print("         L'étape ne s'ignore pas : /usr/bin/python3 -m pip install --user ruff",
              file=sys.stderr)
        return 2
    if arguments.compte_seul:
        print(nb)
        return 0
    print(f"outil : {outil}", file=sys.stderr)
    if brut.strip():
        print("\n".join(brut.strip().splitlines()[-12:]), file=sys.stderr)
    conforme, message = comparer(nb, lire_plafond(racine))
    print(message, file=sys.stdout if conforme else sys.stderr)
    return 0 if conforme else 1


if __name__ == "__main__":
    raise SystemExit(main())
