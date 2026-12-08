"""La carte de reference sauvegardee est celle que le robot avait en memoire.

Mesures du bilan 2026-12-08 : 169 x 87 cellules a 0,05 m, origine (-1,2256 ; -2,3356),
5705 cellules connues, 5223 libres, 482 occupees, 19 isolees. Depuis P15b, le depot ne
garde que .pgm/.yaml ; le graphe serialise vit sous /var/lib/clawbot/maps/.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import yaml
from numpy.lib.stride_tricks import sliding_window_view

RACINE = Path(__file__).resolve().parents[1]
BASE = RACINE / "maps" / "maison_20261208"


def _meta() -> dict:
    return yaml.safe_load(BASE.with_suffix(".yaml").read_text(encoding="utf-8"))


def _grille() -> np.ndarray:
    with BASE.with_suffix(".pgm").open("rb") as flux:
        magic = flux.readline().strip()
        ligne = flux.readline()
        while ligne.startswith(b"#"):
            ligne = flux.readline()
        largeur, hauteur = map(int, ligne.split())
        flux.readline()
        donnees = np.frombuffer(flux.read(), dtype=np.uint8)
    assert magic == b"P5"
    return donnees.reshape(hauteur, largeur)


def _metriques() -> dict:
    grille = _grille()
    occupees = grille <= 50
    libres = grille >= 250
    connues = occupees | libres
    pad = np.pad(occupees.astype(np.uint8), 1)
    voisins = sliding_window_view(pad, (3, 3)).sum(axis=(2, 3)) - occupees.astype(np.uint8)
    return {
        "largeur": int(grille.shape[1]),
        "hauteur": int(grille.shape[0]),
        "connues": int(connues.sum()),
        "libres": int(libres.sum()),
        "occupees": int(occupees.sum()),
        "isolees": int(((voisins == 0) & occupees).sum()),
    }


@pytest.mark.req("REQ-OPS-058")
def test_la_carte_de_reference_est_chargeable():
    meta = _meta()
    assert meta["image"] == "maison_20261208.pgm"
    assert (RACINE / "maps" / meta["image"]).is_file()
    assert meta["resolution"] == pytest.approx(0.05)
    assert meta["origin"][0] == pytest.approx(-1.2256, abs=0.01)
    assert meta["origin"][1] == pytest.approx(-2.3356, abs=0.01)
    grille = _grille()
    assert grille.shape == (87, 169)


@pytest.mark.req("REQ-OPS-058")
def test_les_metriques_sauvegardees_sont_celles_de_la_carte_en_memoire():
    assert _metriques() == {
        "largeur": 169,
        "hauteur": 87,
        "connues": 5705,
        "libres": 5223,
        "occupees": 482,
        "isolees": 19,
    }


@pytest.mark.req("REQ-OPS-058")
def test_le_depot_ne_garde_que_pgm_et_yaml():
    for suffixe in (".posegraph", ".data", ".metriques.json"):
        assert not (RACINE / "maps" / f"maison_20261208{suffixe}").exists(), (
            f"le graphe ou les metriques ne doivent pas rester dans maps/ : {suffixe}")
