"""Boîte 2D + image de profondeur -> position et largeur de l'objet. Aucun import ROS.

Le pixel central d'une boîte ne suffit pas : il peut tomber sur le fond (anse, goulot) ou sur
un trou de mesure. On prend donc le *premier plan* de la boîte : la surface la plus proche qui
occupe une part suffisante des pixels valides, puis la médiane des points de cette surface.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

#: Part centrale de la boîte qui est lue. Les bords contiennent le fond.
PART_CENTRALE = 0.6
#: Centile de profondeur pris comme face avant. 0 serait sensible à un seul pixel aberrant.
CENTILE_AVANT = 10.0
#: Épaisseur de surface conservée derrière la face avant.
EPAISSEUR_M = 0.06
#: En dessous, la mesure n'est pas assez remplie pour être crue.
PIXELS_MIN = 30
REMPLISSAGE_MIN = 0.25


@dataclass(frozen=True)
class Intrinseques:
    fx: float
    fy: float
    cx: float
    cy: float


@dataclass(frozen=True)
class Mesure3D:
    """Point dans le repère optique (x droite, y bas, z avant), en mètres."""

    x: float
    y: float
    z: float
    largeur_m: float
    hauteur_m: float
    remplissage: float
    dispersion_m: float

    def centre(self, rayon_max_m: float = 0.05) -> tuple[float, float, float]:
        """Centre estimé d'un objet à section ronde (balle, bouteille, gobelet).

        La profondeur donne la face visible. Le centre est un demi-diamètre plus loin, sur le
        même rayon optique ; sans ce décalage la pince viserait la surface et pousserait
        l'objet. Le décalage est borné : une boîte trop large ne doit pas l'emporter.
        """
        rayon = min(self.largeur_m / 2.0, rayon_max_m)
        norme = (self.x ** 2 + self.y ** 2 + self.z ** 2) ** 0.5
        f = 1.0 + rayon / norme
        return self.x * f, self.y * f, self.z * f


def profondeur_en_metres(donnees, hauteur: int, largeur: int, encodage: str,
                         pas: int | None = None) -> np.ndarray:
    """Décode 16UC1 (millimètres, robot) ou 32FC1 (mètres, Gazebo). Invalide = NaN."""
    if encodage in ("16UC1", "mono16"):
        type_, facteur = np.dtype("<u2"), 0.001
    elif encodage == "32FC1":
        type_, facteur = np.dtype("<f4"), 1.0
    else:
        raise ValueError(f"encodage de profondeur non pris en charge : {encodage!r}")
    pas = pas or largeur * type_.itemsize
    brut = np.frombuffer(bytes(donnees), dtype=np.uint8)
    if pas < largeur * type_.itemsize or brut.size < pas * hauteur:
        raise ValueError("image de profondeur tronquée")
    lignes = brut[:pas * hauteur].reshape(hauteur, pas)[:, :largeur * type_.itemsize]
    carte = np.ascontiguousarray(lignes).view(type_).astype(np.float32) * facteur
    carte[~np.isfinite(carte) | (carte <= 0.0)] = np.nan
    return carte


def mesurer(carte: np.ndarray, boite: tuple[float, float, float, float], k: Intrinseques,
            z_min: float, z_max: float) -> tuple[Mesure3D | None, str]:
    """Rend (mesure, "") ou (None, motif). `boite` = (x1, y1, x2, y2) en pixels."""
    h, l = carte.shape
    x1, y1, x2, y2 = boite
    if x2 <= x1 or y2 <= y1:
        return None, "BOITE_VIDE"
    marge_x, marge_y = (x2 - x1) * (1 - PART_CENTRALE) / 2, (y2 - y1) * (1 - PART_CENTRALE) / 2
    u1, u2 = max(0, int(round(x1 + marge_x))), min(l, int(round(x2 - marge_x)))
    v1, v2 = max(0, int(round(y1 + marge_y))), min(h, int(round(y2 - marge_y)))
    if u2 <= u1 or v2 <= v1:
        return None, "BOITE_HORS_IMAGE"

    zone = carte[v1:v2, u1:u2]
    valide = np.isfinite(zone)
    remplissage = float(valide.mean())
    if valide.sum() < PIXELS_MIN or remplissage < REMPLISSAGE_MIN:
        return None, "PROFONDEUR_ABSENTE"
    avant = float(np.percentile(zone[valide], CENTILE_AVANT))
    if avant < z_min:
        return None, "TROP_PRES"
    if avant > z_max:
        return None, "TROP_LOIN"

    surface = valide & (zone >= avant - EPAISSEUR_M / 2) & (zone <= avant + EPAISSEUR_M)
    if surface.sum() < PIXELS_MIN:
        return None, "SURFACE_TROP_PETITE"
    lignes, colonnes = np.nonzero(surface)
    z = zone[surface]
    zm = float(np.median(z))
    x = float(np.median((colonnes + u1 - k.cx) * z / k.fx))
    y = float(np.median((lignes + v1 - k.cy) * z / k.fy))

    # Largeur lue sur la surface, pas sur la boîte : YOLO déborde de quelques pixels, et à
    # 1,3 m une boîte trop large de 16 px ajoute 4 cm au diamètre.
    bande = carte[max(0, int(y1)):min(h, int(y2)), max(0, int(x1)):min(l, int(x2))]
    avant_plan = (bande >= avant - EPAISSEUR_M / 2) & (bande <= avant + EPAISSEUR_M)
    cordes = avant_plan.sum(axis=1)
    largeur_px = min(x2 - x1, float(np.percentile(cordes[cordes > 0], 80)))
    return Mesure3D(x=x, y=y, z=zm,
                    largeur_m=float(largeur_px * zm / k.fx),
                    hauteur_m=float((y2 - y1) * zm / k.fy),
                    remplissage=remplissage,
                    dispersion_m=float(np.median(np.abs(z - zm)))), ""


class Filtre:
    """N mesures concordantes avant de rendre une cible : une détection isolée ne suffit pas."""

    def __init__(self, n: int = 5, ecart_max_m: float = 0.02, age_max_s: float = 1.5) -> None:
        self.n, self.ecart_max_m, self.age_max_s = n, ecart_max_m, age_max_s
        self._points: dict[str, list[tuple[float, np.ndarray]]] = {}
        self.motif = ""             # pourquoi le dernier `ajouter` a rendu None
        self.mesures = 0            # mesures encore valables pour cette classe

    def ajouter(self, classe: str, t: float, point) -> np.ndarray | None:
        """Rend la médiane si les `n` dernières mesures tiennent dans `ecart_max_m`."""
        suite = [(a, p) for a, p in self._points.get(classe, []) if 0 <= t - a <= self.age_max_s]
        suite = (suite + [(t, np.asarray(point, dtype=float))])[-self.n:]
        self._points[classe] = suite
        self.motif, self.mesures = "", len(suite)
        if len(suite) < self.n:
            self.motif = "MESURES_INSUFFISANTES"
            return None
        nuage = np.stack([p for _, p in suite])
        mediane = np.median(nuage, axis=0)
        if np.linalg.norm(nuage - mediane, axis=1).max() > self.ecart_max_m:
            # Objet en mouvement, ou deux objets de la même classe vus en alternance.
            self.motif = "CIBLE_INSTABLE"
            return None
        return mediane
