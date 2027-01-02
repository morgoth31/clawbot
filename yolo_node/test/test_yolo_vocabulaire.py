"""P5-07 : changer ce que l'on cherche, par une phrase, sans jamais l'appliquer à moitié."""
from __future__ import annotations

import json

import pytest
from std_msgs.msg import String

from yolo_node.backend import BackendFactice, BackendYoloe, charger_backend
from yolo_node.vocabulaire import VocabulaireInvalide, lire_demande, valider


class BackendDescriptible(BackendFactice):
    def __init__(self):
        super().__init__()
        self.objets = {"balle_rouge": "red ball"}
        self.panne = False

    def definir_objets(self, objets):
        if self.panne:
            raise RuntimeError("encodeur illisible")
        self.objets = dict(objets)


def test_phrase_normalisee():
    assert valider({"tasse": "  Blue   Mug "}) == {"tasse": "blue mug"}


@pytest.mark.parametrize("objets", [
    None, {}, [], {"Balle Rouge": "red ball"}, {"a": ""}, {"a": "x" * 65}, {"a": 3},
    {"a": "red\nball"}, {"a": "$(rm -rf /)"}, {"../x": "ball"},
    {"a": "red ball", "b": "Red  ball"}, {f"o{i}": f"thing {i}" for i in range(21)},
])
def test_refus_en_bloc(objets):
    with pytest.raises(VocabulaireInvalide):
        valider(objets)


@pytest.mark.parametrize("texte", ["", "pas du json", "[]", '{"objets": {"a": "ball"}}',
                                   '{"id": "a b", "objets": {"a": "ball"}}'])
def test_demande_illisible(texte):
    with pytest.raises(VocabulaireInvalide):
        lire_demande(texte)


@pytest.fixture
def noeud():
    from yolo_node.noeud import YoloNode

    n = YoloNode(backend=BackendDescriptible())
    n.accuses = []
    n.pub_vocabulaire.publish = lambda m: n.accuses.append(json.loads(m.data))
    yield n
    n.destroy_node()


def _demander(noeud, **document):
    noeud._sur_vocabulaire(String(data=json.dumps(document)))
    return noeud.accuses[-1]


def test_accuse_porte_l_identifiant_et_la_date(noeud):
    accuse = _demander(noeud, id="r1", objets={"tasse": "blue mug"})
    assert accuse["id"] == "r1" and accuse["applique"] is True and accuse["depuis"] > 0
    assert accuse["objets"] == {"tasse": "blue mug"} == noeud.backend.objets


def test_refus_garde_l_ancien_vocabulaire(noeud):
    accuse = _demander(noeud, id="r2", objets={"tasse": "blue mug", "X": "y"})
    assert accuse["id"] == "r2"
    assert accuse["applique"] is False and "étiquette" in accuse["motif"]
    assert noeud.backend.objets == {"balle_rouge": "red ball"}


def test_panne_d_encodage_rendue_au_demandeur(noeud):
    noeud.backend.panne = True
    accuse = _demander(noeud, id="r3", objets={"tasse": "blue mug"})
    assert accuse["applique"] is False and "encodeur illisible" in accuse["motif"]


def test_yoloe_sans_fichiers_echoue_sans_repli(tmp_path):
    """Un repli sur YOLOv5 publierait d'autres classes sans que personne ne le voie."""
    with pytest.raises(FileNotFoundError):
        charger_backend("yoloe", str(tmp_path / "absent.pt"),
                        encodeur=str(tmp_path / "absent.ts"), objets={"a": "ball"})


def test_backend_yoloe_reel():
    """Seulement si les poids sont là (variables CLAWBOT_YOLOE_MODELE et _ENCODEUR)."""
    import os

    modele, encodeur = (os.environ.get(f"CLAWBOT_YOLOE_{n}", "") for n in ("MODELE", "ENCODEUR"))
    if not (modele and encodeur):
        pytest.skip("poids YOLOE non fournis")
    import numpy as np

    b = BackendYoloe(modele, encodeur, {"rouge": "red ball"}, taille=640)
    # Un disque uni n'est pas reconnu comme une balle : il faut le relief et l'ombre.
    image = np.full((480, 640, 3), 200, np.uint8)
    yy, xx = np.mgrid[:480, :640]
    image[((xx - 325) / 62) ** 2 + ((yy - 300) / 14) ** 2 < 1] = 120
    relief = np.sqrt(np.clip(1 - ((xx - 320) ** 2 + (yy - 240) ** 2) / 60 ** 2, 0, 1))
    lumiere = np.clip(0.25 + 0.75 * relief - (yy - 240) / 200, 0.1, 1)[..., None]
    image = np.where(relief[..., None] > 0, lumiere * (25, 25, 230), image).astype(np.uint8)
    trouvees = b.inferer(image)
    assert trouvees and trouvees[0]["class"] == "rouge"
    boite = trouvees[0]["bbox"]
    assert abs((boite["x1"] + boite["x2"]) / 2 - 320) < 8
    b.definir_objets({"verte": "green ball", "rouge": "red ball"})
    assert max(b.inferer(image), key=lambda d: d["confidence"])["class"] == "rouge"
