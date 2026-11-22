"""P15 — mesures de latence : fenêtre glissante pure (REQ-PERF-001).

Le calcul est isolé du nœud : il porte les percentiles, il se teste sur des séries
connues, et il n'alloue rien une fois la fenêtre créée.
"""
from __future__ import annotations

import pytest

from clawbot_common.latence import FenetreGlissante

pytestmark = pytest.mark.req("REQ-PERF-001")


def test_les_percentiles_suivent_la_definition_lineaire():
    fenetre = FenetreGlissante(taille=100)
    for valeur in range(1, 101):          # 1..100
        fenetre.ajouter(float(valeur))
    assert fenetre.taille() == 100
    assert fenetre.percentile(50) == pytest.approx(50.5, abs=1e-9)
    assert fenetre.percentile(99) == pytest.approx(99.01, abs=1e-9)
    assert fenetre.maximum() == 100.0


def test_la_fenetre_oublie_les_plus_anciens():
    fenetre = FenetreGlissante(taille=10)
    for valeur in range(1, 21):
        fenetre.ajouter(float(valeur))
    assert fenetre.taille() == 10, "600 échantillons au plus : les anciens sortent"
    assert fenetre.maximum() == 20.0
    assert fenetre.minimum() == 11.0


def test_une_fenetre_vide_ne_leve_pas():
    fenetre = FenetreGlissante()
    assert fenetre.taille() == 0
    assert fenetre.percentile(50) == 0.0
    assert fenetre.maximum() == 0.0
    assert fenetre.resume() == {"p50": 0.0, "p99": 0.0, "max": 0.0, "n": 0}


def test_le_resume_porte_les_trois_valeurs_publiees():
    fenetre = FenetreGlissante(taille=600)
    for valeur in (10.0, 20.0, 30.0, 40.0):
        fenetre.ajouter(valeur)
    resume = fenetre.resume()
    assert set(resume) == {"p50", "p99", "max", "n"}
    assert resume["n"] == 4
    assert resume["max"] == 40.0


def test_le_tampon_est_prealloue():
    """Aucune allocation dans le callback : la capacité est fixée à la construction."""
    fenetre = FenetreGlissante(taille=600)
    assert fenetre.capacite == 600
    avant = len(fenetre._valeurs)  # noqa: SLF001 — propriété de performance, pas d'API
    for _ in range(5000):
        fenetre.ajouter(1.0)
    assert len(fenetre._valeurs) == avant, "le tampon ne grandit pas"
    assert len(fenetre._valeurs) == 600
