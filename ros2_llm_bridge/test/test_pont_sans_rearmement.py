"""
Le pont HTTP/LLM ne peut plus réarmer un arrêt d'urgence.

Décision opérateur du 29/12 (livraison 002, arbitrage n°1) : retirer la faculté active
de réarmement E-stop du pont LLM, conserver l'affichage de l'état de sûreté, ne
transmettre aucun jeton opérateur au pont.

Ces tests ne lancent pas ROS : ils vérifient le contrat de l'API et l'absence de client
ROS vers le service de réarmement, ce qui est la partie qui peut être prouvée hors
matériel. L'état de sûreté reste lisible par /system/status et /telemetry.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

RACINE = Path(__file__).resolve().parents[1]
SOURCE = RACINE / "hardware_service.py"


def _module():
    import hardware_service
    return hardware_service


def test_endpoint_estop_reset_refuse_sans_appeler_ros():
    """403 explicite : le tableau de bord ne doit pas croire à un succès silencieux."""
    hs = _module()
    with pytest.raises(HTTPException) as erreur:
        hs.reset_estop()
    assert erreur.value.status_code == 403
    assert "retiré" in erreur.value.detail
    assert "console opérateur" in erreur.value.detail


def test_aucun_client_ros_de_rearmement_ne_subsiste():
    """Retirer l'endpoint ne suffit pas : le client ROS lui-même doit avoir disparu."""
    arbre = ast.parse(SOURCE.read_text(encoding="utf-8"))
    cibles = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Call):
            appel = noeud.func
            if (isinstance(appel, ast.Attribute) and appel.attr == "create_client"
                    and noeud.args and isinstance(noeud.args[0], ast.Name)):
                cibles.append(ast.unparse(noeud.args[0]))
            if (isinstance(appel, ast.Attribute) and appel.attr == "create_client"
                    and noeud.args and isinstance(noeud.args[0], ast.Constant)):
                cibles.append(str(noeud.args[0].value))
    assert "Trigger" not in cibles, (
        "un client Trigger subsiste dans le pont : la faculté de réarmement pourrait "
        "être rebranchée par un futur appel")
    texte = SOURCE.read_text(encoding="utf-8")
    assert "/safety/reset_estop" not in texte.split(
        '"""')[0], "aucun client ne doit viser reset_estop"
    assert "cli_reset_estop" not in texte


def test_etat_de_surete_toujours_lisible():
    """On retire une faculté d'action, pas l'observation : le dashboard doit voir l'état."""
    texte = SOURCE.read_text(encoding="utf-8")
    assert '"/system/status"' in texte or "'/system/status'" in texte
    assert "safety" in texte, "l'état de sûreté doit rester exposé au tableau de bord"
