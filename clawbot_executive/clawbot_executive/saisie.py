"""Cinématique inverse de saisie du bras cinq axes. Aucun import ROS, donc testable partout.

Le groupe `arm` de MoveIt s'arrête à `arm_link5` et pick_ik y cherche une pose 6D. Un bras à
cinq axes ne peut pas satisfaire une pose 6D quelconque : il échoue, ou rend un poignet de
travers. Ici l'orientation n'est pas demandée librement. Le lacet de la pince est imposé par
la position de l'objet (arm_joint1), et il reste un seul choix : le tangage d'approche.

Sortie : des angles articulaires. MoveIt garde son rôle — planifier sans collision — mais sur
un but *articulaire*, que l'exécutif sait déjà envoyer (`ExecuteurMoveIt.executer_pose`).

Convention : `base_link`, mètres, radians ; tangage 0 = pince horizontale, pi/2 = vers le sol.
Les longueurs viennent de `urdf/clawbot.urdf.xacro` ; un test les compare au modèle.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

EPAULE_X = 0.09825
EPAULE_Z = 0.102 + 0.0405
L2 = 0.0829
L3 = 0.0829
#: arm_joint4 -> arm_link5 le long de la pince, et décalage transverse de arm_joint5.
L4 = 0.17455
TRANSVERSE = 0.00215
BUTEE = math.pi / 2
MARGE_BUTEE = math.radians(3.0)

#: Ouverture entre bouts de mors (m) et recul des bouts (m) selon grip_joint. Calculés sur les
#: maillages de rlink2/3 et llink2/3, derniers 8 mm des doigts.
OUVERTURE = ((0.0, 0.0), (-0.2, 0.0119), (-0.4, 0.0233), (-0.6, 0.0336), (-0.8, 0.0426),
             (-1.0, 0.0499), (-1.2, 0.0550), (-1.54, 0.0586))
BOUT = ((0.0, 0.0120), (-0.2, 0.0113), (-0.4, 0.0094), (-0.6, 0.0064), (-0.8, 0.0024),
        (-1.0, -0.0023), (-1.2, -0.0077), (-1.54, -0.0177))
LARGEUR_MAX_M = 0.050
#: Fond utile entre les mors ouverts : au-delà, leurs biellettes se referment sur l'objet.
FOND = -0.035
#: Les mors doivent dépasser le centre de l'objet d'au moins autant pour le tenir.
PRISE_M = 0.004
#: Paume (boîte de arm_link5) : avant et arrière le long de la pince, demi-hauteur dessous.
PAUME = (-0.0475, -0.1019)
PAUME_DESSOUS = 0.0424


@dataclass(frozen=True)
class Plan:
    """Trois buts articulaires consécutifs et deux consignes de pince."""

    approche: tuple[float, ...]
    saisie: tuple[float, ...]
    levee: tuple[float, ...]
    pince_ouverte: float
    pince_serree: float
    tangage: float


def _interpoler(table, x: float, colonne_x: int = 0) -> float:
    lignes = sorted((l[colonne_x], l[1 - colonne_x]) for l in table)
    if x <= lignes[0][0]:
        return lignes[0][1]
    for (xa, ya), (xb, yb) in zip(lignes, lignes[1:]):
        if x <= xb:
            return ya + (yb - ya) * (x - xa) / (xb - xa)
    return lignes[-1][1]


def grip_pour_ouverture(ecart_m: float) -> float:
    return _interpoler(OUVERTURE, ecart_m, colonne_x=1)


def bout_des_mors(grip: float) -> float:
    return _interpoler(BOUT, grip)


def directe(q, outil_m: float) -> tuple[float, float, float, float]:
    """(x, y, z, tangage) du point situé à `outil_m` devant l'origine de arm_link5."""
    a2, a3, a4 = q[1], q[1] + q[2], q[1] + q[2] + q[3]
    r = L2 * math.sin(a2) + L3 * math.sin(a3) + (L4 + outil_m) * math.sin(a4)
    z = L2 * math.cos(a2) + L3 * math.cos(a3) + (L4 + outil_m) * math.cos(a4)
    r, z = r + TRANSVERSE * math.cos(a4), z - TRANSVERSE * math.sin(a4)
    # r est négatif vers l'avant, comme les angles du modèle (axes -z).
    return (EPAULE_X - r * math.cos(q[0]), r * math.sin(q[0]), EPAULE_Z + z,
            -a4 - math.pi / 2)


def inverse(x: float, y: float, z: float, tangage: float, outil_m: float):
    """Angles (q1..q5) amenant la pince en (x, y, z), ou None si c'est hors d'atteinte."""
    dx, dy = x - EPAULE_X, y
    rayon = math.hypot(dx, dy)
    if rayon < 1e-6:
        return None
    q1 = -math.atan2(dy, dx)
    a4 = -(tangage + math.pi / 2)
    # Travail dans le plan du bras, r compté négatif vers l'avant comme les angles.
    bras = L4 + outil_m
    r = -rayon - bras * math.sin(a4) - TRANSVERSE * math.cos(a4)
    h = z - EPAULE_Z - bras * math.cos(a4) + TRANSVERSE * math.sin(a4)
    d2 = r * r + h * h
    c = (d2 - L2 * L2 - L3 * L3) / (2 * L2 * L3)
    if abs(c) > 1.0:
        return None
    for q3 in (-math.acos(c), math.acos(c)):          # coude haut d'abord
        q2 = math.atan2(r, h) - math.atan2(L3 * math.sin(q3), L2 + L3 * math.cos(q3))
        q = (q1, q2, q3, a4 - q2 - q3, 0.0)
        q = tuple((v + math.pi) % (2 * math.pi) - math.pi for v in q)
        if all(abs(v) <= BUTEE - MARGE_BUTEE for v in q[:4]):
            return q
    return None


def garde_au_support(z: float, t: float, outil: float, avance: float) -> float:
    """Hauteur du point le plus bas de la pince (bouts de mors, paume) par rapport à z = 0."""
    bouts = z - avance * math.sin(t)
    paume = min(z + (outil - a) * math.sin(t) - PAUME_DESSOUS * math.cos(t) for a in PAUME)
    return min(bouts, paume)


def point_vise(z: float, largeur_m: float, hauteur_m: float, t: float, outil: float) -> float:
    """Hauteur à viser pour que le haut de l'objet n'atteigne pas le fond de la pince.

    Un objet aussi haut que large (balle) se prend au centre. Un objet haut (bouteille) pris
    par le dessus se prend près du sommet : la pince n'a que 3 cm de profondeur utile.
    """
    if hauteur_m <= 1.2 * largeur_m or math.sin(t) < 1e-3:
        return z
    libre = outil - FOND - largeur_m / 2.0 * math.cos(t)
    return max(z, z + hauteur_m / 2.0 - libre / math.sin(t))


def planifier(objet, largeur_m: float, sol_z: float, hauteur_m: float = 0.0,
              serrage_m: float = 0.006, jeu_m: float = 0.006):
    """Cherche une approche complète. Rend (Plan, "") ou (None, motif).

    `objet` : centre de l'objet dans `base_link`. `sol_z` : hauteur du support (sol ou table)
    dans ce même repère — une **mesure**, car le modèle et le robot diffèrent (voir le plan).

    Le recul et la levée sont essayés du plus ample au plus court, et la levée peut changer de
    tangage : l'objet est déjà tenu, seul le dégagement vertical compte.
    """
    x, y, z_centre = objet
    if largeur_m > LARGEUR_MAX_M:
        return None, "OBJET_TROP_LARGE"
    ouverte = grip_pour_ouverture(min(largeur_m + 0.014, OUVERTURE[-1][1]))
    serree = grip_pour_ouverture(max(0.0, largeur_m - serrage_m))
    # Le centre de l'objet est placé en retrait du bout des mors, pince serrée.
    outil = bout_des_mors(grip_pour_ouverture(largeur_m)) - max(PRISE_M, 0.25 * largeur_m)
    avance = bout_des_mors(ouverte) - outil
    lacet = math.atan2(y, x - EPAULE_X)
    motif = "HORS_ATTEINTE"
    for degres in sorted(range(0, 89, 4), key=lambda d: abs(d - 50)):   # oblique d'abord
        t = math.radians(degres)
        z = point_vise(z_centre, largeur_m, hauteur_m, t, outil)
        saisie = inverse(x, y, z, t, outil)
        if saisie is None:
            continue
        if garde_au_support(z, t, outil, avance) < sol_z + jeu_m:
            motif = "PINCE_DANS_LE_SUPPORT"
            continue
        ux, uy, uz = (math.cos(t) * math.cos(lacet), math.cos(t) * math.sin(lacet),
                      -math.sin(t))
        approche = next((q for r in (0.06, 0.05, 0.04) if (q := inverse(
            x - r * ux, y - r * uy, z - r * uz, t, outil))), None)
        levee = next((q for h in (0.06, 0.05, 0.04) for d in (0, -10, 10, -20, 20, -30, 30)
                      if (q := inverse(x, y, z + h, t + math.radians(d), outil))), None)
        if approche and levee:
            return Plan(approche, saisie, levee, pince_ouverte=ouverte, pince_serree=serree,
                        tangage=t), ""
        motif = "RECUL_IMPOSSIBLE" if approche is None else "LEVEE_IMPOSSIBLE"
    return None, motif


def prise_confirmee(angle_deg: float | None, seuil_deg: float,
                    age_s: float | None = 0.0, age_max_s: float = 1.5) -> str:
    """Détermine si un objet est tenu d'après l'angle mesuré du servo 6 (pince).

    Retourne `"tenu"`, `"vide"` ou `"inconnu"`.
    Un angle absent, négatif (servo muet = -1) ou plus vieux que `age_max_s` rend toujours
    `"inconnu"`, jamais `"tenu"`. Le seuil vient de la configuration (simulation ou robot).
    """
    if angle_deg is None or age_s is None:
        return "inconnu"
    if not (math.isfinite(angle_deg) and math.isfinite(age_s) and math.isfinite(seuil_deg)):
        return "inconnu"
    if angle_deg < 0.0 or age_s < 0.0 or age_s > age_max_s:
        return "inconnu"
    return "tenu" if angle_deg <= seuil_deg else "vide"
