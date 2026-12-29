"""Capacités et garde-fous avant mouvement (REQ-EXEC-002)."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.req("REQ-EXEC-002")


def etats(actives=("base", "lidar")):
    from clawbot_executive.etats import Etats

    etats = Etats()
    etats.capacites = {nom: {"name": nom, "state": "ACTIVE"} for nom in actives}
    etats.safety_state = "ARMED_AUTONOMOUS"
    etats.estop_latched = False
    # Bras dans l'enveloppe validée : sans cela, `move_relative` est refusé
    # ARM_NOT_AT_REST avant même la question de capacité (REQ-ARM-004). Le refus
    # bras hors enveloppe est couvert par test_arm_skills.py.
    etats.maj_servo_angles([90, 180, 0, 0, 90, 149])
    return etats


def test_capacite_inactive_refuse():
    from clawbot_executive.skills import MoveRelative
    from clawbot_executive.registre import Definition

    skill = MoveRelative(Definition(nom="move_relative", description="", params_schema={},
                                    requires=["base", "lidar"], timeout_s=30.0,
                                    bornes={"max_speed_mps": 0.2, "max_distance_m": 2.0}))
    assert skill.check_preconditions(etats(actives=("base",))) == "CAPABILITY_INACTIVE"
    assert skill.check_preconditions(etats()) is None


def test_capacite_inactive_nomme_la_capacite():
    from clawbot_executive.skills import MoveRelative
    from clawbot_executive.registre import Definition

    skill = MoveRelative(Definition(nom="move_relative", description="", params_schema={},
                                    requires=["base", "lidar"], timeout_s=30.0, bornes={}))
    assert "lidar" in skill.detail_precondition(etats(actives=("base",)))


def test_safety_bloquant_avant_mouvement():
    from clawbot_executive.deplacement import code_safety

    assert code_safety(safety_state="ARMED_AUTONOMOUS", estop_latched=False) is None
    # Fail-closed : un état vide, inconnu ou non cartographié refuse le mouvement.
    for etat in ("", "UNKNOWN", "BOOT_INHIBITED", "FAULT_LATCHED", "MAINTENANCE"):
        assert code_safety(safety_state=etat, estop_latched=False) == "SAFETY_NOT_ARMED", etat
    assert code_safety(safety_state="ESTOP_LATCHED", estop_latched=True) == "ESTOP_LATCHED"
    assert code_safety(safety_state="SENSOR_STALE", estop_latched=False) == "SENSOR_STALE"
    assert code_safety(safety_state="HOLD", estop_latched=False) == "SAFETY_HOLD"
    assert code_safety(safety_state="ARMED_AUTONOMOUS", estop_latched=True) == "ESTOP_LATCHED"


@pytest.mark.req("REQ-PERC-005")
def test_dependance_par_camera_pour_capture_image():
    """L'Astra n'exige pas la caméra du poignet : la dépendance suit le paramètre."""
    from pathlib import Path

    from clawbot_executive.registre import charger
    from clawbot_executive.skills import construire

    racine = Path(__file__).resolve().parents[2]
    definitions = charger(racine / "clawbot_executive" / "config" / "skills.yaml")
    skill = construire(definitions["capture_image"])

    assert skill.capacites_requises({"camera": "astra"}) == ["depth_vision"]
    assert skill.capacites_requises({"camera": "wrist"}) == ["wrist_vision"]
    assert skill.capacites_requises({}) == []          # sans paramètre : aucune exigence
