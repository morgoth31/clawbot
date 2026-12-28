"""Tests TDD & BDD-01 pour CB-021 : autorité unique d'arrêt, verrou, BOOT_INHIBITED et priorité.

Traçabilité : S1-02, S1-05, INV-03, INV-04, INV-05, V02, BDD-01.
Exécution pure Python (zéro dépendance rclpy, horloge monotone injectée).
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clawbot_safety"))
sys.path.insert(0, str(ROOT))

from clawbot_safety.safety_core import (  # noqa: E402
    GlobalState,
    SafetyAuthority,
    StopKind,
)
from bridge_mcp.ros_layer import RosLayer  # noqa: E402


def _healthy_sensors():
    return {
        "front_m": 2.0,
        "roll": 0.0,
        "pitch": 0.0,
        "servo2": 90.0,
        "voltage_v": 12.2,
        "age_scan_s": 0.05,
        "age_imu_s": 0.05,
        "age_voltage_s": 0.1,
        "arm_at_rest": True,
    }


def test_boot_starts_inhibited_and_blocks_all_motion():
    """INV-05 : au démarrage, toute autorisation est désactivée (BOOT_INHIBITED)."""
    auth = SafetyAuthority()
    assert auth.global_state == GlobalState.BOOT_INHIBITED
    auth.submit_input("teleop", (0.2, 0.0, 0.0), now_mono=10.0, deadman=True)
    res = auth.step(now_mono=10.05, **_healthy_sensors())
    assert res.cmd == (0.0, 0.0, 0.0)
    assert res.reason == "BOOT_INHIBITED"


def test_bdd01_latched_lock_blocks_admissible_teleop_during_mission():
    """BDD-01 / V02 : mission active + verrou déclenché + téléop admissible -> 0 mouvement, motif visible."""
    auth = SafetyAuthority()
    auth.complete_pbit(passed=True)
    assert auth.global_state == GlobalState.READY_DISARMED
    assert auth.arm_operator(requester="operator_local", mode="autonomous").accepted

    # Mission active
    auth.submit_input("nav", (0.15, 0.0, 0.0), now_mono=20.0)
    res_nav = auth.step(now_mono=20.05, **_healthy_sensors())
    assert res_nav.cmd == (0.15, 0.0, 0.0)

    # Déclenchement d'un verrou de protection
    auth.request_stop(StopKind.SAFETY_LOCK, source="sentinel", reason="obstacle_critique")
    assert auth.global_state == GlobalState.FAULT_LATCHED
    assert auth.estop_latched is True

    # Arrivée d'une commande téléop par ailleurs admissible (homme-mort actif)
    auth.submit_input("teleop", (0.2, 0.0, 0.0), now_mono=20.1, deadman=True)
    res_locked = auth.step(now_mono=20.15, **_healthy_sensors())
    assert res_locked.cmd == (0.0, 0.0, 0.0)
    assert res_locked.estop_latched is True
    assert "obstacle_critique" in res_locked.reason


def test_hermes_voice_and_teleop_cannot_reset_lock():
    """INV-04 / S1-02 : Hermes, voix et téléop ne peuvent jamais lever un verrou de sécurité."""
    auth = SafetyAuthority()
    auth.complete_pbit(passed=True)
    auth.request_stop(StopKind.SAFETY_LOCK, source="mcp", reason="demande_stop")

    for forbidden in ("hermes", "s2", "mcp", "voice", "teleop", ""):
        rep = auth.reset_estop(requester=forbidden, hardware_clear=True, sensors_healthy=True)
        assert rep.accepted is False
        assert auth.estop_latched is True

    # Seul l'opérateur autorisé lève le verrou, sans reprendre de mission ni d'ordre ancien
    rep_ok = auth.reset_estop(requester="operator_local", hardware_clear=True, sensors_healthy=True)
    assert rep_ok.accepted is True
    assert auth.estop_latched is False
    assert auth.global_state == GlobalState.READY_DISARMED


def test_teleop_preempts_autonomous_and_release_stops_without_resume():
    """S1-05 : manette (homme-mort) préempte mission ; relâchement arrête sans reprise auto de la mission."""
    auth = SafetyAuthority()
    auth.complete_pbit(passed=True)
    auth.arm_operator(requester="operator_local", mode="autonomous")

    auth.submit_input("nav", (0.15, 0.0, 0.0), now_mono=30.0)
    auth.submit_input("teleop", (0.25, 0.0, 0.0), now_mono=30.02, deadman=True)
    r1 = auth.step(now_mono=30.05, **_healthy_sensors())
    assert r1.source == "teleop"
    assert r1.cmd == (0.25, 0.0, 0.0)

    # Relâchement homme-mort : arrêt immédiat, ne retombe PAS sur nav !
    auth.submit_input("teleop", (0.25, 0.0, 0.0), now_mono=30.10, deadman=False)
    r2 = auth.step(now_mono=30.12, **_healthy_sensors())
    assert r2.cmd == (0.0, 0.0, 0.0)
    assert r2.source is None
    assert auth.global_state == GlobalState.SAFE_IDLE


def test_stale_command_is_rejected_and_does_not_reappear():
    """S1-05 : un ordre périmé ne doit pas être rejoué."""
    auth = SafetyAuthority(cmd_timeout_s=0.5)
    auth.complete_pbit(passed=True)
    auth.arm_operator(requester="operator_local", mode="manual")
    auth.submit_input("teleop", (0.2, 0.0, 0.0), now_mono=100.0, deadman=True)

    r_stale = auth.step(now_mono=100.6, **_healthy_sensors())
    assert r_stale.cmd == (0.0, 0.0, 0.0)
    assert r_stale.source is None


def test_bridge_mcp_safety_stop_latches_estop_not_cmd_vel():
    """F02 / S1-02 : bridge_mcp.safety_stop() doit publier /safety/estop=true, jamais /cmd_vel."""
    ros = RosLayer()
    ros._run = MagicMock(return_value="publishing #1: std_msgs.msg.Bool(data=True)")
    out = ros.safety_stop()
    called_args = [call.args[0] for call in ros._run.call_args_list]
    assert any("/safety/estop" in cmd and "std_msgs/msg/Bool" in cmd for cmd in called_args)
    assert not any("/cmd_vel" in cmd for cmd in called_args)
    assert out["estop_requested"] is True
    assert out["verified_physical_stop"] is False
