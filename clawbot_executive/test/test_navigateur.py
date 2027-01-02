"""P3-04 : `navigate_to` ne réussit que sur une pose mesurée, et s'annule vraiment."""
from __future__ import annotations

import math
import time
from types import SimpleNamespace as N

import pytest
from clawbot_executive import navigateur as module
from clawbot_executive.etats import Etats
from clawbot_executive.navigateur import Navigateur, ecart
from clawbot_executive.registre import Definition
from clawbot_executive.skills import CANCELED, FAILED, SUCCEEDED, construire


class Futur:
    def __init__(self, valeur=None, fait=True):
        self.valeur, self.fait, self.rappels = valeur, fait, []

    def done(self):
        return self.fait() if callable(self.fait) else self.fait

    def result(self):
        return self.valeur

    def add_done_callback(self, f):
        self.rappels.append(f)


class Nav2:
    """Faux Nav2 : finit après `duree`, ou seulement quand on l'annule."""

    def __init__(self, duree=0.1, statut=4, accepte=True, repond=True, obeit=True, present=True):
        self.__dict__.update(locals())
        self.annulations = 0
        self.fin = math.inf

    def wait_for_server(self, timeout_sec):
        return self.present

    def _annuler(self):
        self.annulations += 1
        if self.obeit:
            self.resultat.valeur.status, self.fin = 5, time.monotonic()

    def send_goal_async(self, goal, feedback_callback):
        self.goal = goal
        self.fin = time.monotonic() + self.duree
        self.resultat = Futur(N(status=self.statut), lambda: time.monotonic() >= self.fin)
        prise = N(accepted=self.accepte, cancel_goal_async=self._annuler,
                  get_result_async=lambda: self.resultat)
        feedback_callback(N(feedback=N(distance_remaining=0.5)))
        self.envoi = Futur(prise, self.repond)
        return self.envoi


class Ctx:
    def __init__(self, nav, pose=(1.0, 2.0, 0.0), params=None, delai=5.0, fige=False, **etat):
        self.params = params or {"x": 1.0, "y": 2.0}
        self.etats = Etats(safety_state="ARMED_AUTONOMOUS", **etat)
        self.avances, self.annuler_a = [], math.inf
        self.fin = time.monotonic() + delai
        self.nav = Navigateur(None, client=nav, fabriquer=lambda *b: b,
                              lire_pose=lambda: pose and (*pose, 1.0 if fige else time.monotonic()))

    def annule(self):
        return time.monotonic() >= self.annuler_a

    def expire(self):
        return time.monotonic() >= self.fin

    def attendre(self, s):
        time.sleep(min(s, 0.01))

    def feedback(self, phase, avance):
        self.avances.append(avance)

    def naviguer(self, but, **k):
        return self.nav.aller(self, but, **k)


def lancer(ctx, **bornes):
    return construire(Definition(nom="navigate_to", params_schema={}, bornes=bornes)).execute(ctx)


@pytest.fixture(autouse=True)
def delais_courts(monkeypatch):
    for nom in ("ATTENTE_ACCEPTATION_S", "ATTENTE_ANNULATION_S", "ATTENTE_POSE_S"):
        monkeypatch.setattr(module, nom, 0.15)


def test_ecart_de_cap_passe_par_pi():
    assert ecart((0, 0, math.pi - 0.05), (3, 4, -math.pi + 0.05)) == pytest.approx((5.0, 0.1))


def test_arrivee_mesuree():
    ctx = Ctx(Nav2(), pose=(1.05, 2.0, 0.1))
    r = lancer(ctx)
    assert r.outcome == SUCCEEDED and r.detail["ecart_m"] == 0.05
    assert ctx.avances


@pytest.mark.parametrize("pose", [(1.3, 2.0, 0.0), (1.0, 2.0, 1.0)])
def test_nav2_dit_oui_la_mesure_dit_non(pose):
    r = lancer(Ctx(Nav2(), pose=pose))
    assert (r.outcome, r.error_code) == (FAILED, "EFFECT_NOT_VERIFIED")


def test_pose_figee_n_est_pas_une_preuve():
    r = lancer(Ctx(Nav2(), fige=True))
    assert r.error_code == "SENSOR_STALE"


def test_sans_localisation_aucun_goal_ne_part():
    nav = Nav2()
    assert lancer(Ctx(nav, pose=None)).error_code == "SENSOR_STALE"
    assert not hasattr(nav, "goal")


@pytest.mark.parametrize("nav, code", [
    (dict(present=False), "CAPABILITY_INACTIVE"), (dict(accepte=False), "GOAL_UNREACHABLE"),
    (dict(statut=6), "GOAL_UNREACHABLE")])
def test_refus_et_abandon(nav, code):
    assert lancer(Ctx(Nav2(**nav))).error_code == code


def test_annulation_confirmee():
    nav = Nav2(duree=10)
    ctx = Ctx(nav)
    ctx.annuler_a = time.monotonic() + 0.05
    assert lancer(ctx).outcome == CANCELED and nav.annulations == 1


def test_annulation_non_confirmee_est_un_echec_sans_relance():
    ctx = Ctx(Nav2(duree=10, obeit=False))
    ctx.annuler_a = 0
    r = lancer(ctx)
    assert r.error_code == "CAPABILITY_CONFLICT" and "pas confirmé" in r.message


def test_goal_accepte_trop_tard_est_annule():
    nav = Nav2(duree=10, repond=False)
    assert lancer(Ctx(nav)).error_code == "TIMEOUT"
    nav.envoi.rappels[0](nav.envoi)
    assert nav.annulations == 1


def test_echeance_annule_nav2():
    nav = Nav2(duree=10)
    assert lancer(Ctx(nav, delai=0.05)).error_code == "TIMEOUT" and nav.annulations == 1


@pytest.mark.parametrize("etat, code", [
    (dict(estop_latched=True), "ESTOP_LATCHED"),
    (dict(protective_stop="OBSTACLE_STOP"), "SAFETY_OBSTACLE")])
def test_arret_de_surete(etat, code):
    nav = Nav2(duree=10)
    assert lancer(Ctx(nav, **etat), arret_max_s=0.05).error_code == code
    assert nav.annulations == 1


def test_obstacle_bref_laisse_nav2_contourner():
    assert lancer(Ctx(Nav2(duree=0.1), protective_stop="OBSTACLE_STOP"),
                  arret_max_s=5).outcome == SUCCEEDED


def test_nombre_non_fini_refuse():
    nav = Nav2()
    assert lancer(Ctx(nav, params={"x": math.nan, "y": 0})).error_code == "INVALID_PARAMS"
    assert not hasattr(nav, "goal")
