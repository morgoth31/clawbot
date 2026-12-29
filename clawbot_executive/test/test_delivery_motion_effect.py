"""DEC-LAB-10 : scénarios sans ROS, aucune commande réelle."""
import math
import json
from clawbot_executive.etats import Etats
from clawbot_executive.registre import Definition
from clawbot_executive.skills import MoveRelative, Rotate, SUCCEEDED, FAILED


class Contexte:
    def __init__(self, params, poses, start=(0, 0, 0)):
        self.params = params
        self.etats = Etats()
        self.etats.safety_state = "ARMED_AUTONOMOUS"
        self.etats.safety_reason = "OK"
        self.t = 10.0
        self.timeout_s = 10.0
        self.poses = iter(poses)
        self.etats.maj_odom(*start, maintenant=self.t)
        self.cmd = []

    def maintenant(self): return self.t
    def annule(self): return False
    def expire(self): return self.t >= 20.0
    def feedback(self, *args): pass
    def publier(self, *cmd): self.cmd.append(cmd)
    def attendre(self, _):
        self.t += 0.2
        sample = next(self.poses, None)
        if sample is not None:
            self.etats.maj_odom(*sample, maintenant=self.t)


def run(cls, params, poses, start=(0, 0, 0)):
    ctx = Contexte(params, poses, start)
    name = "move_relative" if cls is MoveRelative else "rotate"
    result = cls(Definition(name)).execute(ctx)
    assert ctx.cmd[-1] == (0.0, 0.0, 0.0)
    return result


def test_translation_dans_repere_initial():
    issue = run(MoveRelative, {"dx_m": 0.3}, [(0, .1, math.pi/2), (0, .29, math.pi/2)], (0, 0, math.pi/2))
    assert issue.outcome == SUCCEEDED
    assert json.loads(issue.result_json)["avance_m"] == .29


def test_translation_inverse_non_reussie():
    assert run(MoveRelative, {"dx_m": .3}, [(-.3, 0, 0)]).outcome == FAILED


def test_translation_perpendiculaire_non_reussie():
    assert run(MoveRelative, {"dx_m": .3}, [(0, .3, 0)]).outcome == FAILED


def test_perte_odom_en_cours():
    assert run(MoveRelative, {"dx_m": .3}, [(0.01, 0, 0)]).error_code == "ODOM_UNAVAILABLE"


def test_nan_odom():
    assert run(MoveRelative, {"dx_m": .3}, [(float("nan"), 0, 0)]).outcome == FAILED


def test_rotation_negative():
    issue = run(Rotate, {"angle_rad": -.5}, [(0, 0, -.2), (0, 0, -.49)])
    assert issue.outcome == SUCCEEDED
    assert json.loads(issue.result_json)["angle_rad"] == -.49


def test_rotation_inverse_refusee():
    assert run(Rotate, {"angle_rad": -.5}, [(0, 0, .5)]).outcome == FAILED


def test_tour_complet_avec_franchissement_de_pi():
    poses = [(0, 0, v) for v in (1., 2., 3., 4.-2*math.pi, 5.-2*math.pi, 6.-2*math.pi, 0.)]
    assert run(Rotate, {"angle_rad": 2*math.pi}, poses).outcome == SUCCEEDED


def test_age_negatif_ou_non_fini():
    e = Etats(); e.maj_odom(0, 0, 0, maintenant=2)
    assert e.snapshot_odom(1) is None
    assert e.snapshot_odom(float("nan")) is None


def test_cible_non_nulle_sous_tolerance_pas_succes():
    assert run(MoveRelative, {"dx_m": .01}, []).outcome == FAILED
    assert run(Rotate, {"angle_rad": .01}, []).outcome == FAILED


def test_translation_avec_rotation_non_reussie():
    assert run(MoveRelative, {"dx_m": .3}, [(.3, 0, .1)]).outcome == FAILED


def test_rotation_avec_translation_non_reussie():
    assert run(Rotate, {"angle_rad": .5}, [(.1, 0, .5)]).outcome == FAILED
