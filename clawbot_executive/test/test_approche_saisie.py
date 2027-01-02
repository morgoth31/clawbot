"""Tests unitaires sans Gazebo de l'approche en cinq temps (Étape 4)."""
from __future__ import annotations

import math

from clawbot_executive.approche_saisie import (
    AGE_MAX_APPROCHE_S,
    CIBLE_X_M,
    NB_MESURES,
    VITESSE_FINALE_MPS,
    executer_approche,
)


class RobotFictif:
    """Base cinématique idéale pour tester la logique d'approche sans Gazebo."""

    def __init__(self, pose=(0.0, 0.0, 0.0), balle=(1.56, 0.0, 0.141)):
        self.pose = list(pose)
        self.balle = balle
        self.t = 100.0
        self.odom_ok = True
        self.annule_flag = False
        self.vitesses_vues: list[float] = []

    def naviguer(self, x, y, yaw):
        self.pose = [x, y, yaw]
        self.t += 5.0
        return True, "", "ok"

    def mesurer_balle(self, n):
        return [self.balle for _ in range(n)], self.t

    def tourner(self, angle_rad):
        self.pose[2] = math.atan2(math.sin(self.pose[2] + angle_rad),
                                  math.cos(self.pose[2] + angle_rad))
        self.t += 1.0
        return True, "", "ok"

    def avancer(self, dx_m, vitesse_mps):
        self.vitesses_vues.append(vitesse_mps)
        self.pose[0] += dx_m * math.cos(self.pose[2])
        self.pose[1] += dx_m * math.sin(self.pose[2])
        self.t += abs(dx_m) / max(vitesse_mps, 0.05)
        return True, "", "ok"

    def kwargs(self):
        return dict(
            naviguer=self.naviguer,
            mesurer_balle=self.mesurer_balle,
            tourner=self.tourner,
            avancer=self.avancer,
            pose_base_odom=lambda: tuple(self.pose),
            odom_valide=lambda: self.odom_ok,
            annule=lambda: self.annule_flag,
            maintenant=lambda: self.t,
        )


def test_approche_nominale_deux_avances_et_planifier_ok():
    r = RobotFictif(pose=(-0.2, 0.4, 0.5), balle=(1.56, 0.0, 0.141))
    res = executer_approche(balle_initiale_map=(1.56, 0.0), **r.kwargs())
    assert res.ok, res
    assert abs(res.balle_base[0] - CIBLE_X_M) <= 0.03
    assert abs(res.balle_base[1]) <= 0.03
    assert len(r.vitesses_vues) == 2
    assert r.vitesses_vues[-1] <= VITESSE_FINALE_MPS


def test_balle_non_vue_refusee():
    r = RobotFictif()
    kw = r.kwargs()
    kw["mesurer_balle"] = lambda n: ([], r.t)
    res = executer_approche(**kw)
    assert not res.ok and res.code == "OBJECT_NOT_FOUND"


def test_mesures_dispersees_refusees():
    r = RobotFictif()
    kw = r.kwargs()
    mesures = [(1.56 + (0.03 if i == 0 else 0.0), 0.0, 0.141) for i in range(NB_MESURES)]
    kw["mesurer_balle"] = lambda n: (mesures, r.t)
    res = executer_approche(**kw)
    assert not res.ok and res.code == "MESURES_DISPERSEES"


def test_mesure_trop_vieille_refusee():
    r = RobotFictif()
    kw = r.kwargs()
    kw["mesurer_balle"] = lambda n: ([r.balle] * n, r.t - AGE_MAX_APPROCHE_S - 1.0)
    res = executer_approche(**kw)
    assert not res.ok and res.code == "POSITION_PERIMEE"


def test_arret_s1_propage_code_obstacle():
    r = RobotFictif()
    kw = r.kwargs()
    kw["avancer"] = lambda dx, v: (False, "SAFETY_OBSTACLE", "arrêt S1")
    res = executer_approche(**kw)
    assert not res.ok and res.code == "SAFETY_OBSTACLE"


def test_annulation_interrompt_approche():
    r = RobotFictif()
    r.annule_flag = True
    res = executer_approche(**r.kwargs())
    assert not res.ok and res.code == "CANCELED"


def test_point_refuse_par_planifier():
    # Balle trop large (0,08 m > 0,05 m max de la pince) -> planifier() refuse OBJET_TROP_LARGE
    r = RobotFictif(pose=(1.23, 0.0, 0.0), balle=(1.56, 0.0, 0.141))
    res = executer_approche(largeur_balle_m=0.08, **r.kwargs())
    assert not res.ok and res.code == "OBJET_TROP_LARGE"
