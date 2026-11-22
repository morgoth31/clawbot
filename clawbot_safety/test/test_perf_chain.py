"""REQ-PERF-001 — l'arbitre publie la latence de la chaine perception -> consigne.

Les `Twist` n'ont pas d'en-tete : la mesure se prend entre l'horodatage du `/scan` retenu
et la publication de `/cmd_vel_safe` (O01 <= 50 ms, O02 gigue p99 <= 10 ms).
"""
from __future__ import annotations

import os

import pytest

if os.environ.get("ROS_DOMAIN_ID") != "98":
    pytest.skip("test rclpy : domaine 98 requis", allow_module_level=True)

import rclpy  # noqa: E402

from clawbot_safety.arbitrator import Arbitrator  # noqa: E402

pytestmark = pytest.mark.req("REQ-PERF-001")


@pytest.fixture(scope="module", autouse=True)
def contexte():
    if not rclpy.ok():
        rclpy.init()
    yield


def test_l_age_du_scan_utilise_est_mesure():
    noeud = Arbitrator()
    try:
        maintenant = noeud._now()  # noqa: SLF001
        noeud._scan_stamp = maintenant - 0.030  # noqa: SLF001
        age_ms, _ = noeud._mesurer_chain(maintenant)  # noqa: SLF001
        assert age_ms == pytest.approx(30.0, abs=2.0), (
            f"age mesure {age_ms:.1f} ms pour un scan horodate a now-30 ms")
        assert noeud._fenetre_age.maximum() == pytest.approx(30.0, abs=2.0)  # noqa: SLF001
    finally:
        noeud.destroy_node()


def test_la_periode_est_mesuree_entre_deux_publications():
    noeud = Arbitrator()
    try:
        base = noeud._now()  # noqa: SLF001
        noeud._scan_stamp = base  # noqa: SLF001
        noeud._mesurer_chain(base)  # noqa: SLF001
        _, periode = noeud._mesurer_chain(base + 0.050)  # noqa: SLF001
        assert periode == pytest.approx(50.0, abs=2.0)
        assert noeud._fenetre_periode.maximum() == pytest.approx(50.0, abs=2.0)  # noqa: SLF001
    finally:
        noeud.destroy_node()


def test_perf_chain_est_publie_avec_les_trois_valeurs():
    noeud = Arbitrator()
    try:
        assert noeud.pub_perf is not None
        for valeur in (12.0, 18.0, 40.0):
            noeud._fenetre_age.ajouter(valeur)  # noqa: SLF001
        noeud.publier_perf()  # ne leve pas, publie deux DiagnosticStatus
        resume = noeud._fenetre_age.resume()  # noqa: SLF001
        assert resume["max"] == 40.0
        assert resume["p50"] <= resume["p99"] <= resume["max"]
    finally:
        noeud.destroy_node()
