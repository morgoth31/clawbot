"""Le gabarit suit les dimensions déclarées, pas une constante du réflexe."""
import math
import xml.etree.ElementTree as ET

import pytest
from clawbot_sim.geometrie_base import parametres_reflexe


def description():
    racine = ET.Element('robot')
    base = ET.SubElement(racine, 'link', name='base_link')
    c = ET.SubElement(base, 'collision')
    ET.SubElement(ET.SubElement(c, 'geometry'), 'box', size='0.30 0.24 0.08')
    for i, (x, y) in enumerate(((.1125, .105), (-.1125, .105), (.1125, -.105), (-.1125, -.105))):
        nom = f'w{i}_wheel'
        l = ET.SubElement(racine, 'link', name=nom)
        ET.SubElement(ET.SubElement(ET.SubElement(l, 'collision'), 'geometry'), 'cylinder',
                      radius='0.04', length='0.044')
        j = ET.SubElement(racine, 'joint', name=f'{nom}_joint', type='continuous')
        ET.SubElement(j, 'parent', link='base_link')
        ET.SubElement(j, 'child', link=nom)
        ET.SubElement(j, 'origin', xyz=f'{x} {y} 0', rpy=f'{math.pi/2} 0 0')
        ET.SubElement(j, 'axis', xyz='0 0 1')
    for nom, xyz, rpy in (('laser_link', '.105 0 .032', '0 0 0'),
                          ('imu_link', '0 0 0', '0 3.141592653589793 0')):
        ET.SubElement(racine, 'link', name=nom)
        j = ET.SubElement(racine, 'joint', name=f'{nom}_joint', type='fixed')
        ET.SubElement(j, 'parent', link='base_link')
        ET.SubElement(j, 'child', link=nom)
        ET.SubElement(j, 'origin', xyz=xyz, rpy=rpy)
    sensor = ET.SubElement(ET.SubElement(racine, 'gazebo', reference='laser_link'),
                           'sensor', type='gpu_lidar')
    ET.SubElement(ET.SubElement(ET.SubElement(sensor, 'lidar'), 'horizontal'),
                  'samples').text = '360'
    return racine


def params(racine):
    return parametres_reflexe(ET.tostring(racine, encoding='unicode'))


def test_roues_et_deport():
    p = params(description())
    assert p['gabarit_xmin_m'] == pytest.approx(-.1525)
    assert p['gabarit_xmax_m'] == pytest.approx(.1525)
    assert p['gabarit_ymax_m'] == pytest.approx(.127)
    assert p['lidar_x_m'] == pytest.approx(.105)
    assert p['imu_vers_base'][8] == pytest.approx(-1)
    assert p['scan_min_rayons'] == 360


def test_dimensions_non_recopiees():
    r = description()
    r.find(".//link[@name='w0_wheel']//cylinder").set('length', '0.08')
    assert params(r)['gabarit_ymax_m'] == pytest.approx(.145)


def test_roue_sans_collision_refusee():
    r = description()
    l = r.find("link[@name='w0_wheel']")
    l.remove(l.find('collision'))
    with pytest.raises(ValueError):
        params(r)


def test_lidar_sans_resolution_refuse():
    r = description()
    r.find('.//horizontal').clear()
    with pytest.raises(ValueError):
        params(r)
