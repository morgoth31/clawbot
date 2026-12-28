#!/usr/bin/env python3
"""clawbot-maint-ctl (Jalon S04) — Orchestrateur DEV / TEST pour l'autonomie d'ingénierie de Hermes.

Traçabilité : ENG-01, ENG-03, EVO-01, EVO-03, ARCHITECTURE_MAINTENANCE.md.
Périmètre S04 :
  - `status`   : inspecte la branche candidate DEV et la classification A/B/C/D du diff.
  - `classify` : exécute le classificateur déterministe A/B/C/D sur `git diff --name-only`.
  - `test`     : délègue l'exécution exclusivement au wrapper borné `/usr/local/sbin/clawbot-ci-run`
                 (une fois le jalon E_READY qualifié sur l'hôte).
  - Interdit toute écriture sur PROD (`/home/jetson/clawbot`) en S04.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.evolution_classifier import build_dependency_graph, classify_change  # noqa: E402

from clawbot_maint.s05_commands import cmd_diagnose, cmd_evidence, cmd_snapshot  # noqa: E402

CI_WRAPPER = pathlib.Path("/usr/local/sbin/clawbot-ci-run")


def cmd_classify(base_ref: str) -> int:
    out = subprocess.check_output(
        ["git", "-C", str(ROOT), "diff", "--name-only", f"{base_ref}..HEAD"], text=True
    )
    files = [line.strip() for line in out.splitlines() if line.strip()]
    dep_graph = build_dependency_graph(ROOT)
    res = classify_change(files, dependency_graph=dep_graph)
    payload = {
        "base_ref": base_ref,
        "files_count": len(files),
        "category": res.category.name,
        "independent_validation_required": res.independent_validation_required,
        "reasons": list(res.reasons),
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_test(mode: str) -> int:
    if not CI_WRAPPER.exists():
        print(
            json.dumps({
                "status": "BLOCKED_E_READY",
                "reason": f"{CI_WRAPPER} absent : exécuter setup_runner_e_once.sh (opérateur)",
            }),
            file=sys.stderr,
        )
        return 4
    flag = "--self-check-isolation" if mode == "isolation" else "--run-verified"
    return subprocess.call(["sudo", "-n", str(CI_WRAPPER), flag])


def main() -> int:
    parser = argparse.ArgumentParser(prog="clawbot-maint-ctl")
    sub = parser.add_subparsers(dest="action", required=True)
    p_cls = sub.add_parser("classify", help="Classifie le diff courant selon A/B/C/D")
    p_cls.add_argument("--base", default="94eea8f")
    p_tst = sub.add_parser("test", help="Lance le runner CI isolé E_READY")
    p_tst.add_argument("--mode", choices=("isolation", "verified"), default="verified")
    p_snap = sub.add_parser("snapshot", help="Assemble un RobotStateSnapshot en lecture seule")
    p_snap.add_argument("--out", default=None)
    p_diag = sub.add_parser("diagnose", help="Autodiagnostic passif (aucun effet de bord)")
    p_diag.add_argument("--out", default=None)
    p_ev = sub.add_parser("evidence", help="Collecte un dossier de preuves nettoyees")
    p_ev.add_argument("--out", required=True)
    args = parser.parse_args()

    if args.action == "classify":
        return cmd_classify(args.base)
    if args.action == "test":
        return cmd_test(args.mode)
    if args.action == "snapshot":
        return cmd_snapshot(args.out)
    if args.action == "diagnose":
        return cmd_diagnose(args.out)
    if args.action == "evidence":
        return cmd_evidence(args.out)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
