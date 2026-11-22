"""REQ-NET-012 — une seule configuration DDS pour tout le robot.

`orbbec-camera.service` portait seule `FASTRTPS_DEFAULT_PROFILES_FILE` vers un profil UDP
sans mémoire partagée : deux participants qui n'ont pas la même configuration de découverte
ne se voient plus (ADR-002).
"""
from __future__ import annotations

import configparser
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
UNITES = sorted([*REPO.glob("services/*.service"), *REPO.glob("systemd/*.service")])


def _lire(chemin: Path) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    with chemin.open(encoding="utf-8") as flux:
        cp.read_file(flux)
    return cp


@pytest.mark.req("REQ-NET-012")
@pytest.mark.parametrize("unite", UNITES, ids=lambda p: p.name)
def test_aucune_unite_n_isole_sa_configuration_dds(unite):
    cp = _lire(unite)
    for cle in ("ROS_LOCALHOST_ONLY", "FASTRTPS_DEFAULT_PROFILES_FILE", "RMW_IMPLEMENTATION"):
        valeurs = [e for e in cp.get("Service", "Environment", fallback="").split("\n")
                   if e.startswith(cle + "=")]
        assert not valeurs, (
            f"{unite.name} definit {cle} pour elle seule ({valeurs}) : la configuration DDS "
            "doit venir du fichier d'environnement commun (ADR-002)")


@pytest.mark.req("REQ-NET-012")
def test_le_profil_udp_seul_est_marque_obsolete():
    profil = REPO / "fastdds_profile.xml"
    assert profil.is_file()
    assert "OBSOLETE" in profil.read_text(encoding="utf-8"), (
        "le profil UDP seul ne doit plus etre charge : marquez-le obsolete")
    assert "useBuiltinTransports" in profil.read_text(encoding="utf-8")


@pytest.mark.xfail(strict=True, reason=(
    "P14 n'est pas fusionne : des unites portent encore Environment=ROS_DOMAIN_ID=28 au "
    "lieu de lire deploy/env/clawbot.env. Un XPASS signalera qu'il faut retirer ce marqueur."))
@pytest.mark.req("REQ-NET-012")
def test_aucune_unite_ne_fixe_le_domaine_pour_elle_seule():
    fautives = []
    for unite in UNITES:
        cp = _lire(unite)
        if any(e.startswith("ROS_DOMAIN_ID=")
               for e in cp.get("Service", "Environment", fallback="").split("\n")):
            fautives.append(unite.name)
    assert not fautives, (
        f"{len(fautives)} unite(s) fixent ROS_DOMAIN_ID au lieu de lire le fichier commun : "
        + ", ".join(fautives[:6]) + ("…" if len(fautives) > 6 else ""))
