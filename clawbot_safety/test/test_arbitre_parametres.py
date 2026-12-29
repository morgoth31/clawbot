"""Seuils et table d'entrées en paramètres ROS en lecture seule (REQ-OPS-020)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from clawbot_safety import arbitrator  # noqa: E402
from soutien_arbitre import armer, contexte, fermer, parametre_lecture_seule  # noqa: E402

NOMS = [
    "publish_rate_hz",
    "stale_s",
    "cmd_timeout_s",
    "inputs.names",
    "inputs.teleop.topic", "inputs.teleop.priority", "inputs.teleop.timeout_s",
    "inputs.nav.topic", "inputs.nav.priority", "inputs.nav.timeout_s",
    "inputs.skill.topic", "inputs.skill.priority", "inputs.skill.timeout_s",
    # L'entrée « legacy » (/cmd_vel brut) a été retirée de la table par la refonte :
    # une seule voie de commande par source, plus de topic fourre-tout. Elle n'est pas
    # réintroduite ici : REQ-OPS-020 porte sur la table courante (teleop/nav/skill).
]


@pytest.fixture
def arbitre():
    ctx = contexte()
    node = arbitrator.Arbitrator(context=ctx)
    node._horloge = lambda: 1000.0      # horloge lue par l'autorité (_now_mono)
    armer(node)                         # démarrage inhibé : armement explicite
    yield node
    fermer(node, ctx)


@pytest.mark.req("REQ-OPS-020")
@pytest.mark.parametrize("nom", NOMS)
def test_parametre_declare_en_lecture_seule(arbitre, nom):
    assert arbitre.has_parameter(nom), f"{nom} non déclaré"
    assert parametre_lecture_seule(arbitre, nom), f"{nom} devrait être read_only"


@pytest.mark.req("REQ-OPS-020")
def test_valeurs_par_defaut_de_la_table(arbitre):
    assert arbitre.get_parameter("publish_rate_hz").value == 20.0
    assert arbitre.get_parameter("stale_s").value == 2.0
    assert arbitre.get_parameter("cmd_timeout_s").value == 0.5
    assert arbitre.get_parameter("inputs.teleop.topic").value == "/cmd_vel/teleop"
    assert arbitre.get_parameter("inputs.teleop.priority").value == 100
    assert arbitre.get_parameter("inputs.nav.priority").value == 50
    assert arbitre.get_parameter("inputs.skill.priority").value == 40
    assert arbitre.get_parameter("inputs.skill.topic").value == "/cmd_vel/skill"
    # La table ne contient plus d'entrée « legacy » : la vérifier absente est une
    # assertion, pas une omission — un retour silencieux de /cmd_vel non arbitré
    # serait une régression de cloisonnement (CB-020).
    assert not arbitre.has_parameter("inputs.legacy.topic")


@pytest.mark.req("REQ-OPS-020")
def test_yaml_de_configuration_coherent():
    """Le YAML du dépôt décrit la même table que les valeurs par défaut."""
    chemin = RACINE / "clawbot_safety" / "config" / "arbitrator.yaml"
    assert chemin.is_file(), "clawbot_safety/config/arbitrator.yaml manquant"
    doc = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    params = doc["safety_arbitrator"]["ros__parameters"]

    assert params["publish_rate_hz"] == 20.0
    for nom in params["inputs"]["names"]:
        entree = params["inputs"][nom]
        assert {"topic", "priority", "timeout_s"} <= set(entree)
    assert params["inputs"]["teleop"]["priority"] == 100
    assert params["inputs"]["legacy"]["topic"] == "/cmd_vel"