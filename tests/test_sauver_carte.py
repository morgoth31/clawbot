"""L'outil de sauvegarde verifie ses artefacts, compare les metriques et borne la retention."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "scripts"))

import sauver_carte  # noqa: E402

PGM = b"P5\n6 6\n255\n"


def _carte(tmp_path: Path) -> tuple[Path, Path]:
    grille = bytearray([205] * 36)
    positions = {(ligne, colonne) for ligne in range(1, 5) for colonne in range(1, 5)}
    for ligne, colonne in positions:
        grille[ligne * 6 + colonne] = 254
    for ligne, colonne in ((1, 1), (1, 2), (2, 1), (2, 2), (4, 4)):
        grille[ligne * 6 + colonne] = 0
    pgm = tmp_path / "synthetique.pgm"
    pgm.write_bytes(PGM + bytes(grille))
    yaml = tmp_path / "synthetique.yaml"
    yaml.write_text(
        "image: synthetique.pgm\nresolution: 0.05\norigin: [0.0, 0.0, 0.0]\n",
        encoding="utf-8",
    )
    return pgm, yaml


@pytest.mark.req("REQ-OPS-060")
def test_metriques_d_une_grille_synthetique(tmp_path):
    pgm, yaml = _carte(tmp_path)
    m = sauver_carte.metriques(pgm, yaml)
    assert m["largeur"] == 6
    assert m["hauteur"] == 6
    assert m["connues"] == 16
    assert m["libres"] == 11
    assert m["occupees"] == 5
    assert m["isolees"] == 1


@pytest.mark.req("REQ-OPS-060")
def test_un_fichier_absent_ou_vide_est_refuse(tmp_path):
    with pytest.raises(RuntimeError):
        sauver_carte.verifier_fichiers(tmp_path / "absent")
    base = tmp_path / "partiel"
    base.with_suffix(".pgm").write_bytes(b"")
    with pytest.raises(RuntimeError):
        sauver_carte.verifier_fichiers(base)


@pytest.mark.req("REQ-OPS-060")
def test_comparaison_tolere_une_cellule_et_refuse_davantage():
    attendu = {"connues": 100, "libres": 90, "occupees": 10, "isolees": 2,
               "largeur": 10, "hauteur": 10, "origin": [0.0, 0.0]}
    obtenu = dict(attendu, connues=101, occupees=11, isolees=3)
    assert sauver_carte.comparer(attendu, obtenu) == []
    obtenu["connues"] = 102
    assert sauver_carte.comparer(attendu, obtenu)


@pytest.mark.req("REQ-OPS-060")
def test_retention_ne_garde_que_les_n_plus_recentes(tmp_path):
    for jour in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"):
        (tmp_path / jour).mkdir()
    (tmp_path / "notes").mkdir()
    retirees = sauver_carte.rotation_backups(tmp_path, garder=3)
    assert sorted(retirees) == ["2026-12-01", "2026-12-02"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "2026-12-03", "2026-12-04", "2026-12-05", "notes",
    ]


@pytest.mark.req("REQ-OPS-061")
def test_la_sauvegarde_range_la_carte_selon_a7(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "synthetique.pgm").write_bytes(_carte(tmp_path)[0].read_bytes())
    (source / "synthetique.yaml").write_text(
        "image: synthetique.pgm\nresolution: 0.05\norigin: [0.0, 0.0, 0.0]\n",
        encoding="utf-8",
    )
    (source / "synthetique.posegraph").write_bytes(b"graphe")
    (source / "synthetique.data").write_bytes(b"donnees")

    resultat = sauver_carte.ranger_carte(
        source / "synthetique",
        stockage=tmp_path / "var" / "maps",
        depot=tmp_path / "depot",
        nom="essai",
        mission="P15b",
        poses={"map_base_link": [0.055, 0.011, 0.976],
               "odom_base_link": [0.020, -0.025, 1.066]},
    )

    dossier = tmp_path / "var" / "maps" / "essai"
    for nom in ("map.posegraph", "map.data", "map.pgm", "map.yaml", "meta.json"):
        assert (dossier / nom).is_file(), nom
    meta = json.loads((dossier / "meta.json").read_text(encoding="utf-8"))
    assert meta["nom"] == "essai"
    assert meta["mission"] == "P15b"
    assert meta["poses"]["map_base_link"] == pytest.approx([0.055, 0.011, 0.976])
    assert meta["poses"]["odom_base_link"] == pytest.approx([0.020, -0.025, 1.066])
    assert meta["metriques"]["largeur"] == 6
    assert resultat["stockage"] == str(dossier)
    assert yaml.safe_load((dossier / "map.yaml").read_text())["image"] == "map.pgm"

    assert (tmp_path / "depot" / "essai.pgm").is_file()
    assert (tmp_path / "depot" / "essai.yaml").is_file()
    assert yaml.safe_load(
        (tmp_path / "depot" / "essai.yaml").read_text())["image"] == "essai.pgm"
    assert not (tmp_path / "depot" / "essai.posegraph").exists()
    assert not (tmp_path / "depot" / "essai.data").exists()
