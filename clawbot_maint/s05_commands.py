"""Sous-commandes S05 de `clawbot-maint-ctl` — module séparé, sans modification de l'existant.

Traçabilité : CB-052 (S05), DIA-06, ARCHITECTURE_MAINTENANCE.md §2.

**Pourquoi un module séparé.** Le fichier `clawbot_maint_ctl.py` est en cours de modification
par la chaîne d'ingénierie externe au moment de l'écriture de ce module. Pour ne pas créer de
conflit sur un fichier chaud, les trois sous-commandes vivent ici et le raccordement au CLI est
livré sous forme de correctif (`PATCH_maint_ctl_s05.diff`), à appliquer une fois ce fichier
stabilisé. Le comportement est identique : `python3 -m clawbot_maint.s05_commands <action>`.

Actions, toutes en **lecture seule** :

  - `snapshot`  : assemble un `RobotStateSnapshot` (contrat DIA-06) depuis des sondes CLI ;
  - `diagnose`  : applique `AutoDiagnosticEngine` au snapshot et rend les rapports ;
  - `evidence`  : collecte un dossier de preuves horodaté, nettoyé et scellé par SHA-256.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
for chemin in (str(ROOT), str(ROOT / "clawbot_safety")):
    if chemin not in sys.path:
        sys.path.insert(0, chemin)

from clawbot_safety.robot_state_manager import AutoDiagnosticEngine  # noqa: E402

from clawbot_maint import evidence as preuves  # noqa: E402
from clawbot_maint import passive_state  # noqa: E402


def _ecrire_ou_afficher(charge, sortie):
    texte = json.dumps(charge, indent=2, ensure_ascii=False)
    if not sortie:
        print(texte)
        return
    chemin = pathlib.Path(sortie)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")
    print(json.dumps({"status": "ECRIT", "chemin": str(chemin), "octets": len(texte)}))


def cmd_snapshot(sortie: str | None) -> int:
    snapshot, resultats = passive_state.collecter(passive_state.ExecuteurLocal())
    charge = snapshot.to_mcp_snapshot()
    charge["sondes"] = {nom: res.as_evidence() for nom, res in resultats.items()}
    _ecrire_ou_afficher(charge, sortie)
    return 0


def cmd_diagnose(sortie: str | None) -> int:
    snapshot, _ = passive_state.collecter(passive_state.ExecuteurLocal())
    rapports = AutoDiagnosticEngine().analyze(snapshot)
    _ecrire_ou_afficher(
        {
            "contract_version": snapshot.contract_version,
            "at_mono_s": snapshot.timestamp_mono_s,
            "nombre_rapports": len(rapports),
            "rapports": [
                {
                    "anomaly_id": r.anomaly_id,
                    "severity": r.severity,
                    "observed_facts": list(r.observed_facts),
                    "hypotheses": list(r.hypotheses),
                    "affected_capabilities": list(r.affected_capabilities),
                    "proposed_actions": list(r.proposed_actions),
                    "ticket_draft": dict(r.ticket_draft),
                    "side_effects_executed": list(r.side_effects_executed),
                }
                for r in rapports
            ],
        },
        sortie,
    )
    return 0


def cmd_evidence(destination: str) -> int:
    manifeste = preuves.collecter_preuves(pathlib.Path(destination))
    print(json.dumps({
        "status": "OK",
        "resume": preuves.resume(manifeste),
        "manifeste": str(pathlib.Path(destination) / "MANIFESTE.json"),
    }, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="clawbot-maint-ctl s05")
    sub = parser.add_subparsers(dest="action", required=True)
    p_snap = sub.add_parser("snapshot", help="Assemble un RobotStateSnapshot en lecture seule")
    p_snap.add_argument("--out", default=None)
    p_diag = sub.add_parser("diagnose", help="Autodiagnostic passif (aucun effet de bord)")
    p_diag.add_argument("--out", default=None)
    p_ev = sub.add_parser("evidence", help="Collecte un dossier de preuves nettoyées")
    p_ev.add_argument("--out", required=True)
    args = parser.parse_args()

    if args.action == "snapshot":
        return cmd_snapshot(args.out)
    if args.action == "diagnose":
        return cmd_diagnose(args.out)
    if args.action == "evidence":
        return cmd_evidence(args.out)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
