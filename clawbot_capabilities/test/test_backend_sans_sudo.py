"""Le sondage d'état ne doit rien demander à sudo, et ne doit rien écrire dans le journal.

Constat du 2027-01-01 sur le Jetson : `clawbot-capability-manager` avait produit 269 148 entrées
dans le démarrage courant — deux lignes sudo par unité et par cycle de réconciliation, toutes les
5 s. Le journal du robot est volatil et plafonné : ce bruit consommait toute la rétention, au point
que la preuve de démarrage du réflexe n'y était plus lisible.
"""

import subprocess

import pytest

from clawbot_capabilities.backend import SystemdBackend


class _FauxRun:
    """Capture les argv passés à systemctl, sans rien exécuter."""

    def __init__(self, code=0):
        self.appels = []
        self.code = code

    def __call__(self, argv, **kwargs):
        self.appels.append(list(argv))
        return subprocess.CompletedProcess(argv, self.code, "", "")


@pytest.fixture
def faux_run(monkeypatch):
    faux = _FauxRun()
    monkeypatch.setattr(subprocess, "run", faux)
    return faux


def test_is_active_ne_passe_pas_par_sudo(faux_run):
    backend = SystemdBackend()
    backend.est_actif("clawbot-reflexes.service")
    assert faux_run.appels == [["systemctl", "is-active", "--quiet", "clawbot-reflexes.service"]]


def test_is_failed_ne_passe_pas_par_sudo(faux_run):
    backend = SystemdBackend()
    backend.est_en_echec("clawbot-reflexes.service")
    assert faux_run.appels == [["systemctl", "is-failed", "--quiet", "clawbot-reflexes.service"]]


def test_aucun_appel_de_sondage_ne_contient_sudo(faux_run):
    backend = SystemdBackend()
    for _ in range(3):
        backend.est_actif("clawbot-reflexes.service")
        backend.est_en_echec("clawbot-reflexes.service")
    assert all("sudo" not in a[0] for a in faux_run.appels)
    assert len(faux_run.appels) == 6


def test_unite_inactive_rend_faux_sans_lever(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _FauxRun(code=3))
    backend = SystemdBackend()
    assert backend.est_actif("x.service") is False
    assert backend.est_en_echec("x.service") is False


def test_unite_active_rend_vrai(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _FauxRun(code=0))
    backend = SystemdBackend()
    assert backend.est_actif("x.service") is True
