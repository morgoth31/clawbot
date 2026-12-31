import math
from clawbot_sim.verdict_demo import effet_confirme


def test_repere_depart():
    assert effet_confirme('move_relative', {'dx_m': .3},
                         (0,0,math.pi/2), (0,.28,math.pi/2))
    assert not effet_confirme('move_relative', {'dx_m': .3},
                             (0,0,math.pi/2), (.28,0,math.pi/2))


def test_immobile_ne_reussit_pas():
    assert not effet_confirme('move_relative', {'dx_m': .02}, (0,0,0), (0,0,0))
    assert not effet_confirme('rotate', {'angle_rad': .04}, (0,0,0), (0,0,0))


def test_rotation_et_pause():
    assert effet_confirme('rotate', {'angle_rad': 1.57}, (0,0,3.), (0,0,4.55-2*math.pi))
    assert not effet_confirme('rotate', {'angle_rad': 2*math.pi}, (0,0,0), (0,0,0))
    assert not effet_confirme('wait', {'seconds': 1.}, (0,0,0), (.1,0,0))
    assert effet_confirme('wait', {'seconds': 1.}, (0,0,0), (0,0,0))
