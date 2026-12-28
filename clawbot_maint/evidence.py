"""Collecte de preuves nettoyées pour le jalon S05 de `clawbot-maint-ctl` (CB-052).

Traçabilité : CB-052 (S05), ENG-01, ARCHITECTURE_MAINTENANCE.md §2 (`deploy/journal/`),
SPECIFICATION_AUTODIAGNOSTIC.md §1 (« Collecte de preuves : valeurs brutes, horodatage monotone,
extraits de logs nettoyés »).

Ce que le module garantit :

  - il n'écrit **que** dans le répertoire qu'on lui donne, jamais dans PROD ni dans `/tmp` ;
  - il **nettoie** avant d'écrire : jetons, mots de passe, clés, en-têtes d'autorisation et
    empreintes de 64 caractères hexadécimaux sont remplacés, jamais tronqués en silence
    (`[REDACTE]` et le motif qui a déclenché) ;
  - chaque fichier écrit est haché (SHA-256) et l'ensemble est scellé par `MANIFESTE.json` ;
  - un fichier absent ou vide est **consigné comme tel** : une preuve manquante est une
    information, pas un oubli.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: Motifs à neutraliser avant écriture. L'ordre compte : le plus spécifique d'abord.
MOTIFS_SECRETS: Tuple[Tuple[str, str], ...] = (
    (r"(?i)\b(authorization\s*:\s*bearer\s+)\S+", r"\1[REDACTE]"),
    (r"(?i)\b(token|api[_-]?key|apikey|secret|password|passwd|pwd)\b\s*[:=]\s*['\"]?[^\s'\"]{6,}", r"\1=[REDACTE]"),
    (r"\bsk-[A-Za-z0-9]{16,}", "[REDACTE]"),
    (r"\bgh[pousr]_[A-Za-z0-9]{20,}", "[REDACTE]"),
    (r"\b\d{8,10}:[A-Za-z0-9_-]{30,}", "[REDACTE]"),
    (r"\b[0-9a-f]{64}\b", "[REDACTE-EMPREINTE]"),
    (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[COURRIEL]"),
)

#: Commandes de constat, toutes en lecture. Aucune ne modifie l'état du robot.
CONSTATS: Tuple[Tuple[str, Tuple[str, ...], float], ...] = (
    ("unites_robot.txt", ("systemctl", "list-units", "--type=service", "--all", "--no-pager", "--no-legend"), 10.0),
    ("unites_echouees.txt", ("systemctl", "--failed", "--no-pager", "--no-legend"), 10.0),
    ("journal_robot.txt", ("journalctl", "-u", "clawbot-safety-arbitrator", "-u", "clawbot-director",
                           "-u", "ros2-driver-node", "-u", "clawbot-health-monitor",
                           "--since", "-2h", "-n", "400", "--no-pager", "-o", "short-iso"), 20.0),
    ("versions.txt", ("git", "-C", "/home/jetson/clawbot", "log", "-1", "--format=%h %ci %d %s"), 8.0),
    ("reseau.txt", ("ss", "-ltn"), 8.0),
)


@dataclass(frozen=True)
class FichierPreuve:
    nom: str
    octets: int
    sha256: str
    nettoye: bool
    motifs: Tuple[str, ...] = ()


def nettoyer(texte: str) -> Tuple[str, List[str]]:
    """Remplace les motifs sensibles et rend la liste de ceux qui ont déclenché."""
    declenches: List[str] = []
    resultat = texte
    for motif, remplacement in MOTIFS_SECRETS:
        nouveau, nombre = re.subn(motif, remplacement, resultat)
        if nombre:
            declenches.append(f"{motif} ({nombre})")
            resultat = nouveau
    return resultat, declenches


def _hacher(donnees: bytes) -> str:
    return hashlib.sha256(donnees).hexdigest()


def collecter_preuves(destination: pathlib.Path, *, horodatage: Optional[str] = None,
                      executeur=None) -> Dict[str, Any]:
    """Écrit un dossier de preuves horodaté et rend son manifeste.

    `executeur` permet d'injecter un faux lanceur dans les tests : il doit exposer
    `lancer(commande, timeout_s) -> ResultatSonde`. Sans lui, les commandes sont réellement
    lancées (lecture seule).
    """
    dossier = pathlib.Path(destination)
    dossier.mkdir(parents=True, exist_ok=True)
    estampille = horodatage or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    fichiers: List[Dict[str, Any]] = []

    for nom, commande, timeout_s in CONSTATS:
        if executeur is None:
            try:
                proc = subprocess.run(list(commande), capture_output=True, text=True, timeout=timeout_s)
                brut = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
                code = proc.returncode
            except (subprocess.SubprocessError, OSError) as exc:
                brut, code = f"[constat indisponible] {exc}", 127
        else:
            res = executeur.lancer(commande, timeout_s)
            brut = str(res.valeur or res.erreur or "")
            code = res.code_retour
        nettoye_texte, motifs = nettoyer(brut)
        if code != 0:
            nettoye_texte = f"[code de retour {code}]\n" + nettoye_texte
        donnees = nettoye_texte.encode("utf-8")
        (dossier / nom).write_bytes(donnees)
        fichiers.append({
            "nom": nom,
            "octets": len(donnees),
            "sha256": _hacher(donnees),
            "nettoye": bool(motifs),
            "motifs": motifs,
        })

    manifeste = {
        "horodatage": estampille,
        "dossier": str(dossier),
        "nombre_fichiers": len(fichiers),
        "fichiers": fichiers,
        "note": "preuves en lecture seule ; un fichier vide signale une commande muette, "
                "pas une absence de problème",
    }
    (dossier / "MANIFESTE.json").write_text(
        json.dumps(manifeste, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifeste


def resume(manifeste: Dict[str, Any]) -> str:
    """Une ligne lisible par l'opérateur, sans détailler chaque fichier."""
    nettoyes = [f["nom"] for f in manifeste["fichiers"] if f["nettoye"]]
    return (
        f"{manifeste['nombre_fichiers']} preuves dans {manifeste['dossier']} "
        f"({sum(f['octets'] for f in manifeste['fichiers'])} octets)"
        + (f" ; nettoyées : {', '.join(nettoyes)}" if nettoyes else "")
    )


def iter_fichiers(manifeste: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    return iter(manifeste.get("fichiers", []))
