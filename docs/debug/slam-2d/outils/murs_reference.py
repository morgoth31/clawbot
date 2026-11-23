#!/usr/bin/env python3
"""Fige les murs de référence : trois segments choisis à la main, raffinés par moindres carrés.

Pourquoi pas de sélection automatique : la transformée de Hough, sur ce bag, retient les
amas denses autour du robot (les droites y sont tangentes à une tache, pas à un mur) et
laisse passer des structures internes. Le choix des trois murs est donc **une décision
documentée**, prise sur la figure `nuage_complet.png` ; le raffinement, lui, est mesuré.

Entrée `--choix` : JSON
    {"repere": "odom",
     "murs": [{"id": "R1", "extremites": [[x1, y1], [x2, y2]]}, ...]}
Sortie `--out` : mêmes murs, extrémités et normale raffinées par SVD, longueur, support,
écart-type résiduel du nuage autour de la droite.

Le repère est `odom` : c'est celui des poses enregistrées, donc celui dans lequel G1 est
calculé. La carte de référence ne porte pas de transformation `map -> odom` dans ce bag.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np


def nuage_odom(z, p, wmax: float, pas: int) -> np.ndarray:
    t_scan = z["stamps"]
    ranges = z["ranges"]
    thetas = float(z["angle_min"]) + float(z["angle_increment"]) * np.arange(ranges.shape[1])
    px = np.interp(t_scan, p[:, 0], p[:, 1])
    py = np.interp(t_scan, p[:, 0], p[:, 2])
    yaw = np.interp(t_scan, p[:, 0], np.unwrap(p[:, 3]))
    wz = np.interp(t_scan, p[:, 0], p[:, 4])
    pts = []
    for k in np.nonzero(np.abs(wz) < wmax)[0]:
        r = ranges[k]
        ok = np.isfinite(r)
        if ok.sum() < 100:
            continue
        ang = thetas[ok]
        rr = r[ok]
        pts.append(np.column_stack((px[k] + rr * np.cos(yaw[k] + ang),
                                    py[k] + rr * np.sin(yaw[k] + ang)))[::pas])
    if not pts:
        raise SystemExit("aucun scan sous --wmax : élargir la sélection")
    return np.vstack(pts)


def hough(nuage: np.ndarray, dtheta_deg: float = 0.5, drho: float = 0.01, rmax: float = 25.0):
    """Transformée de Hough : propositions de droites, à vérifier sur figure.

    Elle ne sert plus à *choisir* les murs (ses pics sont tangents aux amas denses du robot),
    mais à proposer des candidats quand aucune décision humaine n'est disponible, notamment
    pour une séance de calibration où l'important est la comparaison local/global sur les mêmes
    droites.
    """
    thetas = np.deg2rad(np.arange(0.0, 180.0, dtheta_deg))
    accum = np.zeros((thetas.size, int(2 * rmax / drho) + 1), dtype=np.int32)
    for i, th in enumerate(thetas):
        rho = nuage[:, 0] * np.cos(th) + nuage[:, 1] * np.sin(th)
        idx = ((rho + rmax) / drho).astype(np.int32)
        idx = idx[(idx >= 0) & (idx < accum.shape[1])]
        accum[i] = np.bincount(idx, minlength=accum.shape[1])
    return thetas, accum, rmax


def pics(thetas, accum, rmax, drho, n_max: int = 400):
    """Pics du Hough, voisins supprimés : un pic s'étale sur ses cellules voisines."""
    plat = accum.ravel()
    ordre = np.argsort(plat)[::-1][:n_max]
    out = []
    for k in ordre:
        i, j = divmod(int(k), accum.shape[1])
        th = float(thetas[i])
        rho = float(j * drho - rmax)
        if plat[k] < 300:
            break
        if any(min(abs(th - c["theta"]), np.pi - abs(th - c["theta"])) < np.deg2rad(3.0)
               and abs(rho - c["rho"]) < 0.08 for c in out):
            continue
        out.append({"theta": th, "rho": rho, "support": int(plat[k])})
    return out


def raffiner(nuage, a, b, gate, marge=0.30):
    """Moindres carrés totaux sur les impacts proches du segment, itéré 3 fois."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    direction = (b - a) / np.linalg.norm(b - a)
    inl = nuage
    centre = nuage.mean(axis=0)
    for _ in range(3):
        s = (nuage - a) @ direction
        d = (nuage - a) @ np.array([-direction[1], direction[0]])
        inl = nuage[(np.abs(d) < gate) & (s > -marge) & (s < np.linalg.norm(b - a) + marge)]
        if inl.shape[0] < 50:
            raise SystemExit(f"moins de 50 impacts autour du segment {a} -> {b} : choix invalide")
        centre = inl.mean(axis=0)
        _, _, vt = np.linalg.svd(inl - centre, full_matrices=False)
        direction = vt[0]
        s_inl = (inl - centre) @ direction
        lo, hi = np.percentile(s_inl, [0.5, 99.5])
        a, b = centre + lo * direction, centre + hi * direction
    normale = np.array([-direction[1], direction[0]])
    rho = float(normale @ centre)
    if rho < 0:
        normale, rho = -normale, -rho
    d = (inl - centre) @ normale
    return {"extremites": [[float(a[0]), float(a[1])], [float(b[0]), float(b[1])]],
            "normale": [float(normale[0]), float(normale[1])], "rho": rho,
            "longueur_m": float(np.linalg.norm(b - a)), "support": int(inl.shape[0]),
            "residu_std_cm": float(np.std(d) * 100.0)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", required=True)
    ap.add_argument("--poses", required=True)
    ap.add_argument("--choix", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--figure")
    ap.add_argument("--wmax", type=float, default=0.1)
    ap.add_argument("--pas", type=int, default=3)
    ap.add_argument("--gate", type=float, default=0.06)
    args = ap.parse_args()

    z = np.load(args.scan)
    p = np.loadtxt(args.poses, delimiter=",", skiprows=1)
    nuage = nuage_odom(z, p, args.wmax, args.pas)
    choix = json.loads(Path(args.choix).read_text(encoding="utf-8"))
    print(f"nuage {nuage.shape[0]} points, {len(choix['murs'])} murs à raffiner")

    sortie = {"repere": "odom", "wmax": args.wmax, "gate_m": args.gate,
              "nuage_points": int(nuage.shape[0]), "murs": []}
    for m in choix["murs"]:
        a, b = m["extremites"]
        r = raffiner(nuage, a, b, args.gate)
        r["id"] = m["id"]
        sortie["murs"].append(r)
        print(f"  {r['id']} : {r['longueur_m']:.2f} m, normale "
              f"[{r['normale'][0]:+.3f} {r['normale'][1]:+.3f}], rho {r['rho']:+.3f}, "
              f"{r['support']} impacts, résidu {r['residu_std_cm']:.1f} cm")

    for i in range(len(sortie["murs"])):
        for j in range(i + 1, len(sortie["murs"])):
            c = abs(np.dot(sortie["murs"][i]["normale"], sortie["murs"][j]["normale"]))
            print(f"  {sortie['murs'][i]['id']}/{sortie['murs'][j]['id']} : |cos| = {c:.3f}")
    Path(args.out).write_text(json.dumps(sortie, indent=1), encoding="utf-8")

    if args.figure:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(10, 10))
        ax.hexbin(nuage[:, 0], nuage[:, 1], gridsize=300, bins="log", cmap="inferno")
        for m in sortie["murs"]:
            (x1, y1), (x2, y2) = m["extremites"]
            ax.plot([x1, x2], [y1, y2], "-", lw=2, label=f"{m['id']} {m['longueur_m']:.2f} m")
        ax.set_aspect("equal")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=9)
        ax.set_title("Murs de référence raffinés (repère odom)")
        ax.set_xlabel("x (m)")
        ax.set_ylabel("y (m)")
        fig.tight_layout()
        fig.savefig(args.figure, dpi=120)
        print(f"figure : {args.figure}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
