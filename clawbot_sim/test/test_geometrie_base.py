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


def params(racine, rayons_reels=None):
    return parametres_reflexe(ET.tostring(racine, encoding='unicode'), rayons_reels)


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


def test_rayons_pris_sur_le_capteur_quand_la_description_n_en_porte_pas():
    # Sur le robot, la description ne contient pas de bloc Gazebo : le nombre de rayons est
    # une propriete du capteur en service, pas du modele.
    r = description()
    for gz in r.findall('gazebo'):
        r.remove(gz)
    assert params(r, rayons_reels=720)['scan_min_rayons'] == 720


def test_sans_rayons_ni_description_le_reflexe_refuse_de_demarrer():
    r = description()
    for gz in r.findall('gazebo'):
        r.remove(gz)
    with pytest.raises(ValueError):
        params(r)
    with pytest.raises(ValueError):
        params(r, rayons_reels=0)


def _stl_binaire(chemin, sommets):
    import struct
    with open(chemin, "wb") as f:
        f.write(b"binary".ljust(80, b"\0"))
        f.write(struct.pack("<I", len(sommets) // 3))
        for i in range(0, len(sommets), 3):
            f.write(struct.pack("<fff", 0.0, 0.0, 0.0))
            for s in sommets[i:i + 3]:
                f.write(struct.pack("<fff", *s))
            f.write(struct.pack("<H", 0))
    return str(chemin)


def test_maillage_refuse_sans_resolveur():
    r = description()
    g = r.find("link[@name='base_link']//geometry")
    g.remove(g[0])
    ET.SubElement(g, 'mesh', filename='package://pkg/base.STL')
    with pytest.raises(ValueError):
        params(r, rayons_reels=360)


def test_boite_englobante_du_maillage_remplace_la_boite_declaree(tmp_path):
    # Maillage volontairement plus large que la roue (0,40 m en y contre 0,254 m) : si le
    # maillage n'etait pas lu, le gabarit resterait a 0,127 m et le test echouerait.
    stl = _stl_binaire(tmp_path / "base.STL", [
        (-.05, -.20, -.04), (.05, -.20, -.04), (.05, .20, -.04),
        (-.05, -.20, .04), (.05, .20, .04), (-.05, .20, .04)])
    r = description()
    g = r.find("link[@name='base_link']//geometry")
    g.remove(g[0])
    ET.SubElement(g, 'mesh', filename='package://pkg/base.STL')
    p = parametres_reflexe(ET.tostring(r, encoding='unicode'), 360,
                           resoudre_paquet=lambda _: stl)
    assert p['gabarit_ymax_m'] == pytest.approx(.20, abs=1e-6)
    assert p['gabarit_ymin_m'] == pytest.approx(-.20, abs=1e-6)
    # x reste borne par les roues (0,1125 + 0,04), pas par le maillage reduit a 0,05.
    assert p['gabarit_xmax_m'] == pytest.approx(.1525, abs=1e-6)


def test_maillage_ascii_lu_comme_un_binaire(tmp_path):
    chemin = tmp_path / "ascii.STL"
    chemin.write_text("solid s\nfacet normal 0 0 0\nouter loop\n"
                      "vertex -0.03 0 0\nvertex 0.03 0 0\nvertex 0 0.25 0\n"
                      "endloop\nendfacet\nendsolid s\n")
    from clawbot_sim.geometrie_base import _bornes_stl
    mn, mx = _bornes_stl(str(chemin))
    assert mn == pytest.approx((-0.03, 0.0, 0.0), abs=1e-6)
    assert mx == pytest.approx((0.03, 0.25, 0.0), abs=1e-6)
