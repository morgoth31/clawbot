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


def _bornes_stl(chemin):
    """Boîte englobante d'un maillage STL, binaire ou ASCII.

    Les deux formats se distinguent par la taille : un STL binaire fait exactement
    84 + 50 * n octets. On ne devine pas d'après le mot « solid », que certains outils
    écrivent aussi en tête d'un fichier binaire.
    """
    with open(chemin, "rb") as f:
        donnees = f.read()
    sommets = []
    if len(donnees) >= 84:
        import struct
        n = struct.unpack_from("<I", donnees, 80)[0]
        if len(donnees) == 84 + 50 * n:
            for i in range(n):
                base = 84 + i * 50 + 12
                for j in range(3):
                    sommets.append(struct.unpack_from("<fff", donnees, base + j * 12))
    if not sommets:
        for ligne in donnees.decode("ascii", errors="ignore").splitlines():
            morceaux = ligne.split()
            if len(morceaux) == 4 and morceaux[0] == "vertex":
                sommets.append(tuple(float(x) for x in morceaux[1:]))
    if not sommets:
        raise ValueError(f"maillage illisible: {chemin}")
    return (tuple(min(s[i] for s in sommets) for i in range(3)),
            tuple(max(s[i] for s in sommets) for i in range(3)))


def _bornes_mesh(forme, t, r, resoudre_paquet):
    """Boîte englobante d'un maillage, transformée dans le repère du lien."""
    if resoudre_paquet is None:
        raise ValueError("maillage sans résolveur de paquet: "
                         f"{forme.get('filename')}")
    chemin = resoudre_paquet(forme.get("filename", ""))
    mn, mx = _bornes_stl(chemin)
    echelle = _vecteur(forme.get("scale", "1 1 1"))
    coins = [(echelle[0] * x, echelle[1] * y, echelle[2] * z)
             for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])]
    points = [tuple(t[i] + sum(r[i][k] * c[k] for k in range(3)) for i in range(3))
              for c in coins]
    return ([min(p[i] for p in points) for i in range(3)],
            [max(p[i] for p in points) for i in range(3)])


def parametres_reflexe(description, rayons_reels=None, resoudre_paquet=None):
    """Paramètres du réflexe dérivés de la description.

    Sur le simulateur, le nombre de rayons vient du bloc `<gazebo><sensor>` de la
    description. Sur le robot, la description n'en porte pas : le nombre de rayons est
    alors une propriété du capteur en service, et doit être fourni par `rayons_reels`
    (compté sur `/scan`). Sans l'un ni l'autre, on refuse plutôt que d'inventer.

    Les collisions en maillage : sur le robot, la description X3plus ne décrit la base et les
    roues que par des maillages. On ne les approxime pas à l'œil : `resoudre_paquet` (une
    fonction `package://pkg/chemin -> chemin`) permet de lire le maillage et d'en prendre la
    boîte englobante. Sans résolveur, un maillage reste refusé.
    """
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
            elif forme.tag == "mesh":
                boite = _bornes_mesh(forme, t, r, resoudre_paquet)
                bornes.append((boite[0][0], boite[1][0], boite[0][1], boite[1][1]))
                continue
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
    if len(scans) > 1:
        raise ValueError("capteur LiDAR unique attendu")
    samples = scans[0].find(".//horizontal/samples") if len(scans) == 1 else None
    if samples is not None and int(samples.text) >= 2:
        rayons = int(samples.text)
    elif rayons_reels is not None and int(rayons_reels) >= 2:
        rayons = int(rayons_reels)
    else:
        raise ValueError("nombre de rayons absent")
    imu_r = poses["imu_link"][1]
    return {"gabarit_xmin_m": min(b[0] for b in bornes),
            "gabarit_xmax_m": max(b[1] for b in bornes),
            "gabarit_ymin_m": min(b[2] for b in bornes),
            "gabarit_ymax_m": max(b[3] for b in bornes),
            "lidar_x_m": t[0], "lidar_y_m": t[1],
            "lidar_yaw_rad": math.atan2(r[1][0], r[0][0]),
            "scan_min_rayons": rayons,
            "imu_vers_base": [v for ligne in imu_r for v in ligne]}
