"""REQ-TEST-012 — le cliquet de lint est verifie par un test, pas seulement par check.sh.

Deux tests : le depot reel, et la capacite du comparateur a dire non. Sans le second, le
marqueur serait de complaisance (C05).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "scripts"))

import lint_count  # noqa: E402  (module du depot, pas un paquet installe)


@pytest.mark.req("REQ-TEST-012")
def test_le_depot_reel_tient_le_plafond_de_lint():
    nb, outil, brut = lint_count.compter(RACINE)
    plafond = lint_count.lire_plafond(RACINE)
    conforme, message = lint_count.comparer(nb, plafond)
    assert conforme, f"{message}\noutil : {outil}\n{brut[-2000:]}"


@pytest.mark.req("REQ-TEST-012")
def test_le_comparateur_sait_refuser_un_depassement(tmp_path):
    """Cas negatif : un fichier fautif et un plafond a 0 doivent lever le verdict."""
    conforme, message = lint_count.comparer(3, 0)
    assert not conforme, "un depassement doit etre refuse"
    assert "plafond 0" in message

    conforme, message = lint_count.comparer(0, 0)
    assert conforme, "un compte nul tient un plafond nul"

    conforme, _ = lint_count.comparer(4, 3)
    assert not conforme, "4 > 3 doit etre refuse : aucune tolerance implicite"


@pytest.mark.req("REQ-TEST-012")
def test_le_comptage_voit_une_erreur_reelle(tmp_path):
    """Le compteur, applique a un dossier temporaire fautif, compte au moins une erreur."""
    fautif = tmp_path / "scripts"
    fautif.mkdir()
    (fautif / "fautif.py").write_text("import os\n\n\ndef f( ):\n    return 1\n", encoding="utf-8")
    nb, outil, brut = lint_count.compter(tmp_path)
    assert nb >= 1, f"aucune erreur vue par {outil} sur un fichier fautif :\n{brut}"


@pytest.mark.req("REQ-TEST-011")
def test_l_absence_d_outil_echoue_au_lieu_d_etre_ignoree(monkeypatch):
    monkeypatch.setenv("CLAWBOT_LINT_SANS_OUTIL", "1")
    with pytest.raises(lint_count.OutilAbsent):
        lint_count.compter(RACINE)
