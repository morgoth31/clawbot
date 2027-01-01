"""La cinématique de saisie est comparée au modèle commun, pas à elle-même."""
import importlib.util
import math
import random
import re
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
# Chargement par fichier : `clawbot_executive/__init__` peut tirer ROS, ce module non.
_spec = importlib.util.spec_from_file_location(
    "saisie", RACINE / "clawbot_executive" / "clawbot_executive" / "saisie.py")
S = importlib.util.module_from_spec(_spec)
sys.modules["saisie"] = S
_spec.loader.exec_module(S)

XACRO = (RACINE / "urdf" / "clawbot.urdf.xacro").read_text(encoding="utf-8")


def _joint(nom):
    bloc = re.search(rf'<joint name="{nom}".*?</joint>', XACRO, re.S).group(0)
    o = re.search(r'<origin xyz="([^"]+)" rpy="([^"]+)"', bloc)
    axe = re.search(r'<axis xyz="([^"]+)"', bloc)
    f = lambda t: [float(v) for v in t.split()]  # noqa: E731
    return f(o.group(1)), f(o.group(2)), f(axe.group(1))


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _transfo(xyz, rpy):
    cr, sr, cp, sp, cy, sy = (f(v) for v in rpy for f in (math.cos, math.sin))
    return [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr, xyz[0]],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr, xyz[1]],
            [-sp, cp * sr, cp * cr, xyz[2]], [0, 0, 0, 1]]


def modele(q, outil):
    """Cinématique directe lue dans le xacro : position de l'outil et tangage."""
    t = _transfo([0, 0, 0], [0, 0, 0])
    for i, valeur in enumerate(q, 1):
        xyz, rpy, axe = _joint(f"arm_joint{i}")
        t = _mul(_mul(t, _transfo(xyz, rpy)), _transfo([0, 0, 0], [0, 0, axe[2] * valeur]))
    p = [t[i][2] * outil + t[i][3] for i in range(3)]
    return p, math.atan2(-t[2][2], math.hypot(t[0][2], t[1][2]))


def test_la_cinematique_directe_est_celle_du_modele():
    alea = random.Random(1)
    for _ in range(200):
        q = [alea.uniform(-1.5, 1.5) for _ in range(4)] + [0.0]
        attendu, _ = modele(q, 0.01)
        assert math.dist(attendu, S.directe(q, 0.01)[:3]) < 2e-5


def test_inverse_puis_modele_revient_sur_la_cible():
    alea, resolus = random.Random(2), 0
    for _ in range(2000):
        cible = (alea.uniform(.18, .40), alea.uniform(-.12, .12), alea.uniform(-.06, .25))
        t = math.radians(alea.uniform(0, 88))
        q = S.inverse(*cible, t, 0.0)
        if q is None:
            continue
        resolus += 1
        p, tangage = modele(q, 0.0)
        assert math.dist(p, cible) < 1e-4
        assert abs(tangage - t) < 1e-4
        assert max(abs(v) for v in q[:4]) < S.BUTEE
    assert resolus > 300


@pytest.mark.parametrize("z,sol", [(-0.056, -0.076), (0.044, 0.024)])
def test_une_balle_au_sol_ou_sur_support_bas_est_saisissable(z, sol):
    plan, motif = S.planifier((0.30, 0.0, z), 0.040, sol)
    assert plan, motif
    p, _ = modele(plan.levee, 0.0)
    q, _ = modele(plan.saisie, 0.0)
    assert p[2] - q[2] > 0.03


def test_les_mors_ne_touchent_jamais_le_support():
    for x in (0.22, 0.25, 0.28, 0.31):
        plan, _ = S.planifier((x, 0.0, -0.056), 0.040, -0.076)
        if plan:
            bout, _ = modele(plan.saisie, S.bout_des_mors(plan.pince_ouverte))
            assert bout[2] > -0.076 + 0.007


def test_refus_motives():
    assert S.planifier((0.28, 0, 0), 0.066, -0.076) == (None, "OBJET_TROP_LARGE")
    assert S.planifier((0.90, 0, 0), 0.040, -0.076) == (None, "HORS_ATTEINTE")


def test_la_pince_serre_plus_etroit_que_l_objet():
    plan, _ = S.planifier((0.28, 0.0, -0.041), 0.040, -0.076)
    assert plan.pince_ouverte < S.grip_pour_ouverture(0.040) < plan.pince_serree <= 0.0


def test_un_objet_haut_est_pris_pres_du_sommet_sans_toucher_le_fond():
    largeur, hauteur, sol = 0.040, 0.080, -0.076
    plan, motif = S.planifier((0.29, 0.0, sol + hauteur / 2), largeur, sol, hauteur_m=hauteur)
    assert plan, motif
    outil = S.bout_des_mors(S.grip_pour_ouverture(largeur)) - max(S.PRISE_M, 0.25 * largeur)
    p, _ = modele(plan.saisie, outil)
    t = plan.tangage
    vers_la_paume = (sol + hauteur - p[2]) * math.sin(t) + largeur / 2 * math.cos(t)
    assert vers_la_paume <= outil - S.FOND + 1e-3
    assert p[2] < sol + hauteur                       # la prise reste sur l'objet
