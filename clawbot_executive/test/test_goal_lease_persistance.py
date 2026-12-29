"""Persistance du bail de goal (DEC-LAB-14) — référence pure, sans ROS.

Un bail tenu ne doit pas disparaître avec le processus : après un redémarrage, le
goal de l'exécution précédente n'existe plus et son issue est inconnue. Le bail est
donc relu comme UNCERTAIN, aucun goal n'est admis, et aucun fichier ne le rend — seul
le geste opérateur authentifié le fait.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from clawbot_executive.goal_lease import GoalLease, Phase

pytestmark = [pytest.mark.req("REQ-EXEC-006")]


def _journal(tmp_path: Path) -> Path:
    return tmp_path / "etat" / "goal_lease.json"


def test_bail_actif_relu_comme_incertain(tmp_path):
    chemin = _journal(tmp_path)
    premier = GoalLease(chemin=chemin)
    assert premier.reserve("g-1") is True
    assert premier.response("g-1", accepted=True) is True
    assert json.loads(chemin.read_text())["phase"] == "ACTIVE"

    # Redémarrage : l'exécution est engagée, ni terminée ni révoquée de façon prouvée.
    second = GoalLease(chemin=chemin)
    etat = second.snapshot()
    assert etat.phase is Phase.UNCERTAIN, etat.phase
    assert etat.reprise is True, "l'origine de l'état doit rester lisible"
    assert etat.goal_id == "g-1"
    assert second.reserve("g-2") is False, "un bail repris ne se remplace pas tout seul"


def test_bail_termine_relu_idle(tmp_path):
    chemin = _journal(tmp_path)
    premier = GoalLease(chemin=chemin)
    premier.reserve("g-1")
    premier.response("g-1", accepted=True)
    assert premier.terminal("g-1", ros_status=4) is True
    assert json.loads(chemin.read_text())["phase"] == "IDLE"

    second = GoalLease(chemin=chemin)
    assert second.snapshot().phase is Phase.IDLE
    assert second.snapshot().reprise is False
    assert second.reserve("g-2") is True


def test_journal_absent_ne_bloque_rien(tmp_path):
    bail = GoalLease(chemin=_journal(tmp_path))
    assert bail.snapshot().phase is Phase.IDLE
    assert bail.reserve("g-1") is True


@pytest.mark.parametrize("contenu", ["{ceci n'est pas du json", "[]", '"IDLE"',
                                     '{"phase": "BOGUE", "goal_id": "x"}'])
def test_journal_illisible_ou_inconnu_tient_le_bail(tmp_path, contenu):
    chemin = _journal(tmp_path)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(contenu, encoding="utf-8")

    bail = GoalLease(chemin=chemin)
    etat = bail.snapshot()
    assert etat.phase is Phase.UNCERTAIN, f"contenu {contenu!r} relu comme {etat.phase}"
    assert bail.reserve("g-2") is False


def test_force_idle_rend_et_persiste(tmp_path):
    chemin = _journal(tmp_path)
    premier = GoalLease(chemin=chemin)
    premier.reserve("g-1")
    premier.response("g-1", accepted=True)

    second = GoalLease(chemin=chemin)
    assert second.snapshot().phase is Phase.UNCERTAIN
    assert second.force_idle(raison="operateur:test") is True
    assert second.snapshot().phase is Phase.IDLE
    assert second.snapshot().reprise is False
    assert second.force_idle() is False, "idempotent : rien à rendre"

    troisieme = GoalLease(chemin=chemin)
    assert troisieme.snapshot().phase is Phase.IDLE
    assert troisieme.reserve("g-2") is True


def test_reconcile_reste_refuse_sans_changer_letat(tmp_path):
    chemin = _journal(tmp_path)
    bail = GoalLease(chemin=chemin)
    bail.reserve("g-1")
    bail.response("g-1", accepted=True)
    avant = chemin.read_text(encoding="utf-8")

    assert bail.reconcile("g-1", evidence="deadbeef") is False
    assert bail.reconcile("g-1", evidence=str(chemin)) is False
    assert bail.snapshot().phase is Phase.ACTIVE
    assert chemin.read_text(encoding="utf-8") == avant, "un refus ne réécrit pas l'état"


def test_aucun_fichier_temporaire_residuel(tmp_path):
    chemin = _journal(tmp_path)
    bail = GoalLease(chemin=chemin)
    for identifiant in ("g-1", "g-2"):
        bail.reserve(identifiant)
        bail.response(identifiant, accepted=True)
        bail.terminal(identifiant, ros_status=4)
    restes = sorted(p.name for p in chemin.parent.iterdir())
    assert restes == ["goal_lease.json"], restes


def test_statut_terminal_invalide_laisse_uncertain(tmp_path):
    chemin = _journal(tmp_path)
    bail = GoalLease(chemin=chemin)
    bail.reserve("g-1")
    bail.response("g-1", accepted=True)
    assert bail.terminal("g-1", ros_status=0) is False
    assert bail.snapshot().phase is Phase.UNCERTAIN
    assert json.loads(chemin.read_text())["phase"] == "UNCERTAIN"
