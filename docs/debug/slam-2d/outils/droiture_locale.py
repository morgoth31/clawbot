#!/usr/bin/env python3
"""Droiture *locale* d'un mur dans un seul scan — l'indicateur qui départage deux mécanismes.

Pourquoi un autre indicateur. G1 global (écart à une droite de mur figée) augmente avec la
vitesse de rotation, mais le recalage point par point n'en retire que 5 à 10 %. Deux causes
restent possibles et G1 ne les sépare pas :

  (A) la mesure se dégrade pendant la rotation (vibration du support, portée) : le défaut est
      local, il doit donc apparaître aussi sur 30 cm de mur ;
  (B) la rotation fait glisser l'échantillonnage le long du mur, et un mur réel n'est pas plan :
      le défaut est à grande échelle, il doit disparaître sur 30 cm de mur.

Méthode. Pour chaque scan et chaque mur, on garde les impacts proches de la droite du mur,
puis on découpe leur étendue tangentielle en fenêtres de `--fenetre` mètres (pas de 50 %) et on
ajuste une droite sur chaque fenêtre (moindres carrés totaux). G1 local du scan = médiane des
écarts-types par fenêtre. On publie ensuite la médiane par tranche de |w|.

Ce que cet indicateur ignore, volontairement : la pose du robot (une erreur de lacet décale le
scan entier, pas la forme d'un mur dans un scan) et la forme globale du mur (on ajuste localement).

Entrées : --scan scan.npz, --poses poses.csv, --murs murs_reference.json (pour identifier les murs
et leur étendue), --fenetre 0.30, --gate 0.10.
Sortie : tableau par mur et par tranche, JSON si --sortie.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

TRANCHES = (("arret", 0.0, 0.1), ("moyen", 0.1, 0.4), ("rotation", 0.4, 1e9))


def charger(scan_npz: Path, poses_csv: Path):
    with np.load(scan_npz) as z:
        donnees = {k: z[k] for k in ("stamps", "ranges", "scan_time", "time_increment",
                                     "angle_min", "angle_increment")}
    p = np.loadtxt(poses_csv, delimiter=",", skiprows=1)
    return donnees, p


def g1_local_scan(qx, qy, mur, fenetre, gate, min_points=12):
    """Médiane des écarts-types locaux, sur les fenêtres de `fenetre` m le long du mur."""
    nx, ny = mur["normale"]
    rho = mur["rho"]
    (x1, y1), (x2, y2) = mur["extremites"]
    ux, uy = x2 - x1, y2 - y1
    longueur = float(np.hypot(ux, uy))
    ux, uy = ux / longueur, uy / longueur
    d = qx * nx + qy * ny - rho
    s = (qx - x1) * ux + (qy - y1) * uy
    sel = (np.abs(d) < gate) & (s > -0.2) & (s < longueur + 0.2)
    if sel.sum() < min_points:
        return None
    s_sel = s[sel]
    p_sel = np.column_stack((qx[sel], qy[sel]))
    debut, fin = s_sel.min(), s_sel.max()
    if fin - debut < fenetre:
        return None
    valeurs = []
    bornes = np.arange(debut, fin - fenetre + 1e-9, fenetre / 2.0)
    for b0 in bornes:
        m = (s_sel >= b0) & (s_sel <= b0 + fenetre)
        if m.sum() < min_points:
            continue
        pts = p_sel[m]
        centre = pts.mean(axis=0)
        _, _, vt = np.linalg.svd(pts - centre, full_matrices=False)
        direction = vt[0]
        normale = np.array([-direction[1], direction[0]])
        valeurs.append(float(np.std((pts - centre) @ normale)) * 100.0)
    if not valeurs:
        return None
    return float(np.median(valeurs))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", required=True)
    ap.add_argument("--poses", required=True)
    ap.add_argument("--murs", required=True)
    ap.add_argument("--fenetre", type=float, default=0.30)
    ap.add_argument("--gate", type=float, default=0.10)
    ap.add_argument("--sortie")
    args = ap.parse_args()

    z, p = charger(Path(args.scan), Path(args.poses))
    murs = json.loads(Path(args.murs).read_text(encoding="utf-8"))["murs"]
    t_scan = z["stamps"]
    wz = np.interp(t_scan, p[:, 0], p[:, 4])
    yaw = np.interp(t_scan, p[:, 0], np.unwrap(p[:, 3]))
    pxo = np.interp(t_scan, p[:, 0], p[:, 1])
    pyo = np.interp(t_scan, p[:, 0], p[:, 2])
    thetas = float(z["angle_min"]) + float(z["angle_increment"]) * np.arange(z["ranges"].shape[1])

    mesures = {m["id"]: {nom: [] for nom, _, _ in TRANCHES} for m in murs}
    for k in range(t_scan.size):
        r = z["ranges"][k]
        ok = np.isfinite(r)
        if ok.sum() < 100:
            continue
        c, s = np.cos(yaw[k]), np.sin(yaw[k])
        lx = r[ok] * np.cos(thetas[ok])
        ly = r[ok] * np.sin(thetas[ok])
        qx = pxo[k] + c * lx - s * ly
        qy = pyo[k] + s * lx + c * ly
        w = abs(float(wz[k]))
        tranche = next(nom for nom, lo, hi in TRANCHES if lo <= w < hi)
        for m in murs:
            v = g1_local_scan(qx, qy, m, args.fenetre, args.gate)
            if v is not None:
                mesures[m["id"]][tranche].append(v)

    resume = {}
    for mid, tr in mesures.items():
        resume[mid] = {}
        for nom, _lo, _hi in TRANCHES:
            v = tr[nom]
            resume[mid][nom] = {"n_scans": len(v),
                                "median_cm": float(np.median(v)) if v else None,
                                "p10_cm": float(np.percentile(v, 10)) if v else None,
                                "p90_cm": float(np.percentile(v, 90)) if v else None}
    print(f"fenêtre locale {args.fenetre:.2f} m, gate {args.gate:.2f} m")
    for mid, tr in resume.items():
        print(f"  {mid} : " + " | ".join(
            f"{nom} {v['median_cm']:.2f} cm (n={v['n_scans']})" if v["median_cm"] is not None
            else f"{nom} —" for nom, v in tr.items()))
    a = np.median(mesures[murs[0]["id"]]["arret"]) if mesures[murs[0]["id"]]["arret"] else None
    if args.sortie:
        Path(args.sortie).write_text(json.dumps({"parametres": vars(args), "par_mur": resume},
                                                indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
