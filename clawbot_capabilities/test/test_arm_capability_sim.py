"""Vérifie la capacité `arm` ajoutée en simulation sans modifier les autres seuils (Étape 5)."""
from pathlib import Path

from clawbot_capabilities.manifeste import charger

MANIFESTE = Path(__file__).parents[1] / "config" / "capabilities_sim.yaml"


def test_capacite_arm_sim_declaree_et_autres_seuils_inchanges():
    m = charger(MANIFESTE)
    assert "arm" in m
    arm = m["arm"]
    assert not arm.managed and not arm.units
    assert "base" in arm.requires
    topics = [r.get("topic") for r in arm.ready_when if "topic" in r]
    actions = [r.get("action") for r in arm.ready_when if "action" in r]
    assert "/arm/servo_angles" in topics
    assert "/arm_controller/follow_joint_trajectory" in actions
    assert "/grip_controller/follow_joint_trajectory" in actions

    # Seuils des autres capacités strictement inchangés
    base_rw = {r.get("topic"): r for r in m["base"].ready_when if "topic" in r}
    assert base_rw["/odom"]["min_hz"] == 8.0 and base_rw["/odom"]["max_age_s"] == 0.5
    assert base_rw["/cmd_vel_safe"]["min_hz"] == 18.0 and base_rw["/cmd_vel_safe"]["max_age_s"] == 0.3
    lidar_rw = m["lidar"].ready_when[0]
    assert lidar_rw["topic"] == "/scan" and lidar_rw["min_hz"] == 8.0 and lidar_rw["max_age_s"] == 0.5
