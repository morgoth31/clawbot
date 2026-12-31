"""Enveloppe SIM dérivée de l'URDF généré (collisions primitives).

Base et descendants fixes + roues cylindriques. Les articulations du bras ne
sont pas incluses : le permis de mouvement exige leur pose de transport mesurée.
Les maillages et mécanismes non reconnus sont refusés, pas approximés en silence.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET


def _vecteur(texte, n=3):
    v = tuple(float(x) for x in texte.split())
    if len(v) != n or not all(math.isfinite(x) for x in v):
        raise ValueError(f"vecteur invalide: {texte}")
    return v


def _rotation(rpy):
    r, p, y = rpy
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return ((cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr),
            (sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr),
            (-sp, cp*sr, cp*cr))


def _origine(element):
    o = element.find("origin")
    return ((_vecteur(o.get("xyz", "0 0 0")), _rotation(_vecteur(o.get("rpy", "0 0 0"))))
            if o is not None else ((0., 0., 0.), _rotation((0., 0., 0.))))


def _composer(a, b):
    ta, ra = a
    tb, rb = b
    t = tuple(ta[i] + sum(ra[i][k]*tb[k] for k in range(3)) for i in range(3))
    r = tuple(tuple(sum(ra[i][k]*rb[k][j] for k in range(3)) for j in range(3))
              for i in range(3))
    return t, r


def parametres_reflexe(description):
    racine = ET.fromstring(description)
    liens = {l.get("name"): l for l in racine.findall("link")}
    joints = racine.findall("joint")
    poses = {"base_link": ((0., 0., 0.), _rotation((0., 0., 0.)))}
    roues = set()
    while True:
        nouveau = False
        for j in joints:
            parent, enfant = j.find("parent").get("link"), j.find("child").get("link")
            if parent not in poses or enfant in poses:
                continue
            roue = j.get("type") == "continuous" and enfant.endswith("_wheel")
            if j.get("type") != "fixed" and not roue:
                continue
            if roue:
                if _vecteur(j.find("axis").get("xyz")) != (0., 0., 1.):
                    raise ValueError(f"axe de roue non pris en charge: {enfant}")
                roues.add(enfant)
            poses[enfant] = _composer(poses[parent], _origine(j))
            nouveau = True
        if not nouveau:
            break
    if len(roues) != 4:
        raise ValueError("quatre roues attendues")
    bornes = []
    for nom, pose in poses.items():
        collisions = liens[nom].findall("collision")
        if (nom in roues or nom == "base_link") and not collisions:
            raise ValueError(f"collision absente: {nom}")
        for c in collisions:
            t, r = _composer(pose, _origine(c))
            g = c.find("geometry")
            if g is None or len(g) != 1:
                raise ValueError(f"collision non reconnue: {nom}")
            forme = g[0]
            if forme.tag == "box" and nom not in roues:
                d = _vecteur(forme.get("size"))
                if min(d) <= 0:
                    raise ValueError("boite invalide")
                demi = [sum(abs(r[i][k])*d[k]/2 for k in range(3)) for i in (0, 1)]
            elif forme.tag == "cylinder":
                rayon, longueur = float(forme.get("radius")), float(forme.get("length"))
                if not all(math.isfinite(x) and x > 0 for x in (rayon, longueur)):
                    raise ValueError("cylindre invalide")
                if nom in roues and _origine(c) != ((0., 0., 0.), _rotation((0., 0., 0.))):
                    raise ValueError("roue non coaxiale")
                demi = [rayon*math.hypot(r[i][0], r[i][1])+longueur/2*abs(r[i][2])
                        for i in (0, 1)]
            else:
                raise ValueError(f"collision non prise en charge: {nom}/{forme.tag}")
            bornes.append((t[0]-demi[0], t[0]+demi[0], t[1]-demi[1], t[1]+demi[1]))
    if not bornes or "laser_link" not in poses or "imu_link" not in poses:
        raise ValueError("description incomplete")
    t, r = poses["laser_link"]
    if any(abs(x) > 1e-6 for x in (r[2][0], r[2][1], r[0][2], r[1][2], r[2][2]-1)):
        raise ValueError("LiDAR non horizontal")
    # Le nombre de rayons vient du capteur déclaré, pas d'un seuil codé en dur.
    scans = [s for gz in racine.findall("gazebo") if gz.get("reference") == "laser_link"
             for s in gz.findall("sensor") if s.get("type") in ("gpu_lidar", "gpu_ray", "ray", "lidar")]
    if len(scans) != 1:
        raise ValueError("capteur LiDAR unique attendu")
    samples = scans[0].find(".//horizontal/samples")
    if samples is None or int(samples.text) < 2:
        raise ValueError("nombre de rayons absent")
    imu_r = poses["imu_link"][1]
    return {"gabarit_xmin_m": min(b[0] for b in bornes),
            "gabarit_xmax_m": max(b[1] for b in bornes),
            "gabarit_ymin_m": min(b[2] for b in bornes),
            "gabarit_ymax_m": max(b[3] for b in bornes),
            "lidar_x_m": t[0], "lidar_y_m": t[1],
            "lidar_yaw_rad": math.atan2(r[1][0], r[0][0]),
            "scan_min_rayons": int(samples.text),
            "imu_vers_base": [v for ligne in imu_r for v in ligne]}
