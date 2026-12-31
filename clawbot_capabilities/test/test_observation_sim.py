from pathlib import Path

import pytest
from clawbot_capabilities.controleur import Controleur, Etat, Code
from clawbot_capabilities.manifeste import Capacite, Manifeste, charger
from clawbot_capabilities.sondes import SondeTopic


class Sonde:
    def __init__(self):
        self.ok = False

    def preter(self):
        return self.ok


def test_observer_sans_inventer_etats():
    m = Manifeste({
        'nav': Capacite('nav', managed=False, requires=['base']),
        'base': Capacite('base', managed=False),
        'arm': Capacite('arm', managed=False),
    })
    sondes = {'nav': Sonde(), 'base': Sonde()}
    ctl = Controleur(m, None, lambda c: [sondes[c.nom]] if c.nom in sondes else [],
                     observation_seule=True)
    ctl.reconcilier()
    assert ctl.actives() == set()
    sondes['nav'].ok = True
    ctl.reconcilier()
    assert ctl.actives() == set()
    sondes['base'].ok = True
    ctl.reconcilier()
    assert ctl.actives() == {'base', 'nav'}
    assert ctl.demander('base', True).code == Code.ALREADY_IN_STATE
    assert not ctl.demander('base', False).success
    sondes['base'].ok = False
    ctl.reconcilier()
    assert ctl.actives() == set()
    assert ctl.etiquette('arm') == Etat.INACTIVE
    assert not ctl.demander('arm', True).success


def test_observer_refuse_unites_reelles():
    m = Manifeste({'base': Capacite('base', units=['real.service'], managed=False)})
    with pytest.raises(ValueError):
        Controleur(m, None, lambda _: [], observation_seule=True)


def test_manifeste_sim():
    m = charger(Path(__file__).parents[1] / 'config' / 'capabilities_sim.yaml')
    assert not m['mapping'].conflicts and not m['navigation'].conflicts
    assert all(not c.units and not c.managed for c in m.values())
    assert not m['arm'].ready_when


def test_frequence_et_fraicheur(monkeypatch):
    import clawbot_capabilities.sondes as mod
    s = SondeTopic(None, '/scan', min_hz=8, max_age_s=.5)
    monkeypatch.setattr(s, '_ouvrir', lambda: True)
    monkeypatch.setattr(mod.time, 'monotonic', lambda: 10.)
    s.horodatages.extend([8. + i / 10 for i in range(20)])
    assert s.preter()
    monkeypatch.setattr(mod.time, 'monotonic', lambda: 11.)
    assert not s.preter()
    s.horodatages.clear()
    s.horodatages.extend([8., 9., 10.8])
    assert not s.preter()
