#!/usr/bin/env python3
"""Auto-test de l'instrument : le modèle de distorsion et le sens de la correction.

Un instrument de mesure non testé peut produire une conclusion fausse avec des chiffres
justes. Ce test construit un cas dont la réponse est connue — un robot qui tourne devant un
mur droit — et vérifie trois choses :

1. sans correction, le nuage est étalé (la distorsion existe dans le modèle) ;
2. la correction `R(+Δψ)` annule l'étalement ;
3. la correction `R(−Δψ)` le **double** : c'est la faute de signe qui a été commise une fois
   dans `mesure_murs.py`, et qui aurait fait conclure « la compensation ne marche pas ».

Sortie 0 si tout est conforme, 1 sinon.
"""
from __future__ import annotations

import sys

import numpy as np

T_SCAN = 0.1      # durée d'un tour de lidar (s)
N_POINTS = 2000   # points par tour
OMEGA = 0.78      # vitesse de rotation (rad/s) — maximum autorisé par la téléopération
DISTANCE = 3.0    # distance du mur (m)


def nuage(mur_distance: float = DISTANCE, omega: float = OMEGA):
    """Points tels que le capteur les publie : (angle dans le repère laser, portée)."""
    theta = -np.pi + 2 * np.pi * np.arange(N_POINTS) / N_POINTS
    tau = (theta + np.pi) / (2 * np.pi) * T_SCAN          # index croissant = temps croissant
    psi = omega * tau                                      # lacet du robot à l'instant du point
    direction = theta + psi                                # direction vraie dans le monde
    cos = np.cos(direction)
    portee = np.where(cos > 0.2, mur_distance / np.maximum(cos, 1e-9), np.nan)
    return theta, portee, tau


def ecart_cm(px, py, mur_distance: float = DISTANCE) -> float:
    return float(np.nanstd(px - mur_distance) * 100.0)


def main() -> int:
    theta, portee, tau = nuage()
    px = portee * np.cos(theta)
    py = portee * np.sin(theta)
    psi = OMEGA * tau

    sans = ecart_cm(px, py)
    bon = faux = None
    for nom, signe in (("R(-dpsi)", -1.0), ("R(+dpsi)", +1.0)):
        c, s = np.cos(signe * psi), np.sin(signe * psi)
        val = ecart_cm(c * px - s * py, s * px + c * py)
        print(f"  {nom:9s} : {val:6.2f} cm")
        if nom == "R(+dpsi)":
            bon = val
        else:
            faux = val
    print(f"  sans correction : {sans:6.2f} cm")

    echecs = []
    if sans < 10.0:
        echecs.append("le modèle ne produit pas de distorsion : le test ne prouve rien")
    if bon is None or bon > 0.5:
        echecs.append(f"R(+dpsi) laisse {bon:.2f} cm : la correction ne recolle pas le mur")
    if faux is None or faux < 1.8 * sans:
        echecs.append(f"R(-dpsi) ne dégrade pas (×{faux / sans:.2f}) : le test ne distingue pas le signe")

    # contrôle négatif : sans rotation, aucune correction ne doit être nécessaire
    _, portee0, _ = nuage(omega=0.0)
    px0 = portee0 * np.cos(theta)
    if abs(ecart_cm(px0, np.zeros_like(px0))) > 0.5:
        echecs.append("à l'arrêt le modèle devrait être exact")

    for e in echecs:
        print(f"ÉCHEC : {e}", file=sys.stderr)
    print("CONFORME" if not echecs else "NON CONFORME")
    return 0 if not echecs else 1


if __name__ == "__main__":
    sys.exit(main())
