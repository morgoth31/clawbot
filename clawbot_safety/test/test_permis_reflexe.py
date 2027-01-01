"""Contrat temporaire entre le cycle de vie existant et le reflexe SIM."""
from clawbot_safety.safety_core import SafetyAuthority, StopKind


def arme(mode='autonomous'):
    a = SafetyAuthority(operator_token='token-test-fictif')
    assert a.complete_pbit(True).accepted
    assert a.arm_operator('operator_t0', mode, 'token-test-fictif').accepted
    return a


def test_boot_and_transport():
    a = SafetyAuthority()
    assert a.permis_reflexe(True, 0) == 'blocked'
    a = arme()
    assert a.permis_reflexe(False, 1) == 'blocked'
    assert a.permis_reflexe(True, 1) == 'autonomous'


def test_stop_and_reset():
    a = arme()
    a.request_stop(StopKind.SAFETY_LOCK, 'test')
    assert a.permis_reflexe(True, 1) == 'blocked'
    assert a.reset_estop('operator_t0', True, True, 'token-test-fictif').accepted
    assert a.permis_reflexe(True, 2) == 'blocked'


def test_manual_deadman():
    a = arme('manual')
    assert a.permis_reflexe(True, 1) == 'blocked'
    a.update_deadman(True, 1)
    assert a.permis_reflexe(True, 1.1) == 'manual'
    assert a.permis_reflexe(True, 100) == 'blocked'


def test_suspension_and_disarm():
    a = arme()
    a.resume_required = True
    assert a.permis_reflexe(True, 1) == 'blocked'
    a.resume_required = False
    a.disarm()
    assert a.permis_reflexe(True, 1) == 'blocked'
