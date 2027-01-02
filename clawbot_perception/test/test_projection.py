import math

import numpy as np
import pytest

from clawbot_perception.projection import Filtre, Intrinseques, mesurer, profondeur_en_metres

K = Intrinseques(546.05, 546.05, 319.5, 239.5)


def scene(x, y, z, rayon, fond=2.5):
    """Sphère devant un mur, rendue par lancer de rayon."""
    v, u = np.mgrid[0:480, 0:640]
    d = np.stack([(u - K.cx) / K.fx, (v - K.cy) / K.fy, np.ones_like(u, float)], -1)
    c = np.array([x, y, z])
    a, b = (d * d).sum(-1), (d @ c)
    delta = b * b - a * (c @ c - rayon ** 2)
    t = np.where(delta > 0, (b - np.sqrt(np.maximum(delta, 0))) / a, fond)
    touche = delta > 0
    vs, us = np.nonzero(touche)
    return t.astype(np.float32), (us.min(), vs.min(), us.max() + 1, vs.max() + 1)


@pytest.mark.parametrize("x,y,z", [(0, 0, 1.3), (0.35, 0.2, 1.3), (-0.5, 0.3, 2.0)])
def test_centre_de_la_balle_a_moins_d_un_centimetre(x, y, z):
    carte, boite = scene(x, y, z, 0.035)
    m, motif = mesurer(carte, boite, K, 0.6, 3.5)
    assert motif == ""
    assert math.dist(m.centre(), (x, y, z)) < 0.01


def test_le_fond_dans_la_boite_ne_tire_pas_la_mesure():
    carte, (x1, y1, x2, y2) = scene(0.1, 0.1, 1.3, 0.035)
    m, _ = mesurer(carte, (x1 - 8, y1 - 8, x2 + 8, y2 + 8), K, 0.6, 3.5)
    assert abs(m.centre()[2] - 1.3) < 0.02


def test_zone_aveugle_et_trous_sont_refuses_avec_un_motif():
    vide = np.full((480, 640), np.nan, np.float32)
    assert mesurer(vide, (300, 200, 340, 240), K, 0.6, 3.5) == (None, "PROFONDEUR_ABSENTE")
    pres = np.full((480, 640), 0.4, np.float32)
    assert mesurer(pres, (300, 200, 340, 240), K, 0.6, 3.5)[1] == "TROP_PRES"
    assert mesurer(pres, (700, 200, 740, 240), K, 0.6, 3.5)[1] == "BOITE_HORS_IMAGE"


def test_millimetres_et_metres_donnent_la_meme_carte():
    mm = np.array([[1300, 0], [2000, 1]], dtype="<u2")
    m = np.array([[1.3, np.inf], [2.0, 0.001]], dtype="<f4")
    a = profondeur_en_metres(mm.tobytes(), 2, 2, "16UC1")
    b = profondeur_en_metres(m.tobytes(), 2, 2, "32FC1")
    np.testing.assert_allclose(a, b, atol=1e-6, equal_nan=True)
    with pytest.raises(ValueError):
        profondeur_en_metres(mm.tobytes(), 2, 2, "rgb8")
    with pytest.raises(ValueError):
        profondeur_en_metres(mm.tobytes()[:4], 2, 2, "16UC1")


def test_filtre_exige_des_mesures_concordantes_et_recentes():
    f = Filtre(n=3, ecart_max_m=0.02, age_max_s=1.0)
    assert f.ajouter("balle", 0.0, (1, 0, 0)) is None
    assert f.ajouter("balle", 0.2, (1.005, 0, 0)) is None
    assert f.ajouter("balle", 0.4, (1.0, 0.004, 0)) is not None
    assert f.ajouter("balle", 0.6, (1.3, 0, 0)) is None      # saut : plus de concordance
    assert f.ajouter("balle", 5.0, (1.3, 0, 0)) is None      # les anciennes ont expiré


def test_le_filtre_dit_pourquoi_il_se_tait():
    f = Filtre(n=2, ecart_max_m=0.02, age_max_s=1.0)
    f.ajouter("balle", 0.0, (1, 0, 0))
    assert (f.motif, f.mesures) == ("MESURES_INSUFFISANTES", 1)
    f.ajouter("balle", 0.2, (1.3, 0, 0))
    assert f.motif == "CIBLE_INSTABLE"
    f.ajouter("balle", 0.4, (1.3, 0, 0))
    assert f.motif == "" and f.mesures == 2
    f.ajouter("balle", 3.0, (1.3, 0, 0))                     # détecteur trop lent
    assert (f.motif, f.mesures) == ("MESURES_INSUFFISANTES", 1)
