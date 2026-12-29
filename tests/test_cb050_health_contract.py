"""Tests du contrat de santé unifié `/clawbot/health` (CB-050, partie non critique).

Écrits pendant que `E_READY` n'est pas qualifié : préparés, non exécutés. Le test unitaire
exige `rclpy` importable (le module `serveur` en dépend au chargement) mais **aucun nœud en
cours ni robot** : il appelle le rappel avec un objet qui a la forme de
`clawbot_interfaces/msg/RobotHealth`.

Sur le code d'avant correction, ce test est **rouge** : `_sur_sante` lisait `message.data`,
attribut absent d'un `RobotHealth`, et levait `AttributeError`. C'est la preuve que le défaut
F10 (abonné `std_msgs/String` sur un topic publié en `RobotHealth`) n'était pas seulement une
absence de données : le chemin de traitement lui-même était faux.
"""
import pathlib
import sys
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clawbot_interfaces"))


def _message_robot_health(**surcharges):
    champs = dict(
        level=1,
        active_capabilities=["base", "lidar", "mapping"],
        stale_flows=["/camera/depth/image_raw"],
        safety_state="OK",
        estop_latched=False,
        voltage=12.0,
        detail_json='{"max_callback_ms": 5.37}',
    )
    champs.update(surcharges)
    return SimpleNamespace(**champs)


def _classe_serveur():
    """Classe qui porte le rappel de santé.

    Le module a renommé l'ancien `ServeurMCP` en `ClawbotMCP` lors du passage au
    nœud unique : l'exigence REQ-MCP-030 et le comportement attendu sont inchangés,
    seul le nom public a changé. On résout le nom courant plutôt que de figer un
    alias, pour que le test suive le contrat réellement exposé.
    """
    from clawbot_mcp import serveur

    for nom in ("ClawbotMCP", "ServeurMCP"):
        classe = getattr(serveur, nom, None)
        if classe is not None and hasattr(classe, "_sur_sante"):
            return classe
    raise AssertionError("aucune classe exposant _sur_sante dans clawbot_mcp.serveur")


@pytest.mark.req("REQ-MCP-030")
def test_le_rappel_de_sante_lit_un_robot_health_et_non_un_string():
    ServeurMCP = _classe_serveur()

    faux_noeud = SimpleNamespace(derniere_sante={})
    message = _message_robot_health()

    ServeurMCP._sur_sante(faux_noeud, message)

    sante = faux_noeud.derniere_sante
    assert sante["level"] == 1
    assert sante["safety_state"] == "OK"
    assert sante["estop_latched"] is False
    assert sante["voltage"] == 12.0
    assert sante["active_capabilities"] == ["base", "lidar", "mapping"]
    assert sante["stale_flows"] == ["/camera/depth/image_raw"]
    # le détail JSON de health_monitor est fusionné, sans écraser les champs typés
    assert sante["max_callback_ms"] == 5.37


@pytest.mark.req("REQ-MCP-030")
def test_un_detail_json_illisible_ne_perd_pas_les_champs_types():
    ServeurMCP = _classe_serveur()

    faux_noeud = SimpleNamespace(derniere_sante={})
    ServeurMCP._sur_sante(faux_noeud, _message_robot_health(detail_json="{tronque"))

    assert faux_noeud.derniere_sante["level"] == 1
    assert faux_noeud.derniere_sante["safety_state"] == "OK"