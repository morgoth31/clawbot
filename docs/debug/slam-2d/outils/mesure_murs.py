#!/usr/bin/env python3
"""G1 — épaisseur des murs vue par les scans, sans slam_toolbox.

Principe : chaque impact est projeté dans le repère `odom` avec la pose enregistrée de
l'odométrie, puis on mesure son écart perpendiculaire à la droite du mur de référence.
G1 est l'écart-type de cet écart, par mur et par tranche de vitesse de rotation au moment du
scan. Aucune dépendance au seuil d'occupation, à la rastérisation ni au mode du SLAM.

Entrées
  --scan       scan.npz      (outils/extraire_bag.py)
  --poses      poses.csv     (idem)
  --murs       murs_reference.json
  --imu        imu.csv       optionnel ; donne la *forme* du lacet entre deux poses
  --delta      secondes ajoutées à l'instant du scan pour choisir la pose (décalage)
  --delta-sweep MIN MAX PAS  balayage complet, avec figure G1(delta)
  --compensation none|points  none : pose unique pour le scan entier
                              points : lacet interpolé à l'instant de chaque point
  --sens croissant|decroissant  sens temporel du tableau de points du scan
  --couture DEG  angle (dans le repère du scan) où le tour commence
  --scans all|rotation  sélection des scans (rotation : |wz| >= --wmin)
  --gate M       distance perpendiculaire maximale pour rattacher un impact au mur

Sortie : JSON (par mur, par tranche), tableau sur la sortie standard, PNG si --figure.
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
        # matérialiser : un NpzFile décompresse à chaque accès, ce qui rend la boucle par scan
        # 3000 fois plus lente qu'elle ne devrait l'être.
        donnees = {k: z[k] for k in ("stamps", "ranges", "scan_time", "time_increment",
                                     "angle_min", "angle_increment")}
    p = np.loadtxt(poses_csv, delimiter=",", skiprows=1)
    return donnees, p


class Lacet:
    """Lacet continu : ancre sur /odom, forme fine sur /imu entre deux poses."""

    def __init__(self, p, imu_csv: Path | None):
        self.t = p[:, 0]
        self.yaw = np.unwrap(p[:, 3])
        self.wz = p[:, 4]
        self.imu_t = self.imu_cum = None
        if imu_csv is not None and Path(imu_csv).is_file():
            imu = np.loadtxt(imu_csv, delimiter=",", skiprows=1)
            if imu.shape[0] > 10:
                t = imu[:, 0]
                dt = np.diff(t, prepend=t[0])
                self.imu_t = t
                self.imu_cum = np.cumsum(imu[:, 1] * dt)

    def __call__(self, t):
        t = np.asarray(t, dtype=float)
        base = np.interp(t, self.t, self.yaw)
        if self.imu_t is None:
            return base
        i = np.clip(np.searchsorted(self.t, t) - 1, 0, len(self.t) - 2)
        t0, t1 = self.t[i], self.t[i + 1]
        cum = np.interp(t, self.imu_t, self.imu_cum)
        c0 = np.interp(t0, self.imu_t, self.imu_cum)
        c1 = np.interp(t1, self.imu_t, self.imu_cum)
        den = c1 - c0
        ok = np.abs(den) > 1e-9
        frac = np.where(ok, (cum - c0) / np.where(ok, den, 1.0), (t - t0) / (t1 - t0))
        return self.yaw[i] + frac * (self.yaw[i + 1] - self.yaw[i])


def instants_points(z, k: int, sens: str, couture_deg: float) -> np.ndarray:
    """Écart temporel de chaque point au début du tour, en secondes."""
    n = z["ranges"].shape[1]
    thetas = float(z["angle_min"]) + float(z["angle_increment"]) * np.arange(n)
    couture = np.deg2rad(couture_deg)
    if sens == "croissant":
        d = np.mod(thetas - couture, 2 * np.pi)
    else:
        d = np.mod(couture - thetas, 2 * np.pi)
    return d / (2 * np.pi) * float(z["scan_time"][k])


def mesure(z, p, murs, delta, compensation, sens, couture, gate, selection, wmin, imu):
    lacet = Lacet(p, imu)
    t_scan = z["stamps"]
    wz = np.interp(t_scan, p[:, 0], p[:, 4])
    if selection == "rotation":
        idx = np.nonzero(np.abs(wz) >= wmin)[0]
    else:
        idx = np.arange(t_scan.size)

    # par mur et par tranche : moments par scan (moyenne, variance, n), pour séparer
    # l'épaisseur *intra-scan* (distorsion du scan) de la dispersion *inter-scans*
    # (erreur de pose d'un scan à l'autre).
    compteur = {m["id"]: {nom: [] for nom, _, _ in TRANCHES} for m in murs}
    par_scan = {m["id"]: {nom: [] for nom, _, _ in TRANCHES} for m in murs}
    for k in idx:
        r = z["ranges"][k]
        ok = np.isfinite(r)
        if ok.sum() < 100:
            continue
        thetas = float(z["angle_min"]) + float(z["angle_increment"]) * np.arange(r.size)
        ang = thetas[ok]
        rr = r[ok]
        px = rr * np.cos(ang)
        py = rr * np.sin(ang)
        t = float(t_scan[k]) + delta
        if compensation == "points2d":
            tau = instants_points(z, k, sens, couture)[ok]
            ti = float(t_scan[k]) + tau
            yawi = lacet(ti)
            ci, si = np.cos(yawi), np.sin(yawi)
            xi = np.interp(ti, p[:, 0], p[:, 1])
            yi = np.interp(ti, p[:, 0], p[:, 2])
            qx = xi + ci * px - si * py
            qy = yi + si * px + ci * py
            w = abs(float(np.interp(t_scan[k], p[:, 0], p[:, 4])))
            tranche = next(nom for nom, lo, hi in TRANCHES if lo <= w < hi)
            for m in murs:
                nx, ny = m["normale"]
                d = qx * nx + qy * ny - m["rho"]
                (x1, y1), (x2, y2) = m["extremites"]
                ux, uy = x2 - x1, y2 - y1
                ln = np.hypot(ux, uy)
                ux, uy = ux / ln, uy / ln
                s_proj = (qx - x1) * ux + (qy - y1) * uy
                sel = (np.abs(d) < gate) & (s_proj > -0.2) & (s_proj < ln + 0.2)
                if sel.any():
                    compteur[m["id"]][tranche].append(d[sel])
                    if sel.sum() >= 5:
                        par_scan[m["id"]][tranche].append((float(np.mean(d[sel])),
                                                           float(np.var(d[sel])), int(sel.sum())))
            continue
        if compensation == "points":
            tau = instants_points(z, k, sens, couture)[ok]
            dpsi = lacet(float(t_scan[k]) + tau) - lacet(float(t_scan[k]))
            # Le capteur mesure l'angle dans SON repère à l'instant t_i : la direction vraie
            # vaut theta_i + psi(t_i). Le SLAM applique psi(stamp) à tout le scan : il faut
            # donc tourner de +dpsi, pas de -dpsi. Vérifié sur modèle synthétique
            # (outils/test_mesure_murs.py) : -dpsi double l'écart, +dpsi l'annule.
            c, s = np.cos(dpsi), np.sin(dpsi)
            px, py = c * px - s * py, s * px + c * py
        yaw = float(lacet(t))
        c, s = np.cos(yaw), np.sin(yaw)
        qx = np.interp(t, p[:, 0], p[:, 1]) + c * px - s * py
        qy = np.interp(t, p[:, 0], p[:, 2]) + s * px + c * py
        w = abs(float(np.interp(t_scan[k], p[:, 0], p[:, 4])))
        tranche = next(nom for nom, lo, hi in TRANCHES if lo <= w < hi)
        for m in murs:
            nx, ny = m["normale"]
            d = qx * nx + qy * ny - m["rho"]
            (x1, y1), (x2, y2) = m["extremites"]
            ux, uy = x2 - x1, y2 - y1
            ln = np.hypot(ux, uy)
            ux, uy = ux / ln, uy / ln
            s_proj = (qx - x1) * ux + (qy - y1) * uy
            sel = (np.abs(d) < gate) & (s_proj > -0.2) & (s_proj < ln + 0.2)
            if sel.any():
                compteur[m["id"]][tranche].append(d[sel])
                if sel.sum() >= 5:
                    par_scan[m["id"]][tranche].append((float(np.mean(d[sel])),
                                                       float(np.var(d[sel])), int(sel.sum())))
    return compteur, par_scan


def decomposition(par_scan):
    """Épaisseur intra-scan (moyenne des variances) contre dispersion inter-scans."""
    out = {}
    for mid, tranches in par_scan.items():
        out[mid] = {}
        for nom, _lo, _hi in TRANCHES:
            lst = tranches[nom]
            if not lst:
                out[mid][nom] = {"n_scans": 0, "g1_intra_cm": None, "g1_inter_cm": None}
                continue
            n = np.array([x[2] for x in lst], dtype=float)
            var = np.array([x[1] for x in lst])
            moy = np.array([x[0] for x in lst])
            intra = float(np.sqrt(np.sum(var * n) / n.sum()) * 100.0)
            inter = float(np.std(moy) * 100.0)
            out[mid][nom] = {"n_scans": int(len(lst)), "g1_intra_cm": intra,
                             "g1_inter_cm": inter,
                             "g1_total_cm": float(np.sqrt(intra ** 2 + inter ** 2))}
    return out


def resume(compteur):
    out = {}
    for mid, tranches in compteur.items():
        out[mid] = {}
        for nom, _lo, _hi in TRANCHES:
            d = np.concatenate(tranches[nom]) if tranches[nom] else np.array([])
            out[mid][nom] = {"n": int(d.size),
                             "g1_cm": float(np.std(d) * 100.0) if d.size > 2 else None,
                             "biais_cm": float(np.mean(d) * 100.0) if d.size else None}
    return out


def agreger(res):
    """G1 global par tranche : écart-type poolé, pondéré par le nombre d'impacts."""
    out = {}
    for nom, _lo, _hi in TRANCHES:
        poids, somme, carre = 0, 0.0, 0.0
        for mid, tr in res.items():
            v = tr[nom]
            if v["n"] < 3 or v["g1_cm"] is None:
                continue
            n = v["n"]
            poids += n
            somme += n * v["biais_cm"]
            carre += n * (v["g1_cm"] ** 2 + v["biais_cm"] ** 2)
        if poids:
            moy = somme / poids
            out[nom] = {"n": poids, "g1_cm": float(np.sqrt(max(0.0, carre / poids - moy ** 2))),
                        "biais_cm": float(moy)}
        else:
            out[nom] = {"n": 0, "g1_cm": None, "biais_cm": None}
    a = out["arret"]["g1_cm"]
    b = out["rotation"]["g1_cm"]
    out["rapport_rotation_sur_arret"] = (b / a) if (a and b) else None
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", required=True)
    ap.add_argument("--poses", required=True)
    ap.add_argument("--murs", required=True)
    ap.add_argument("--imu")
    ap.add_argument("--delta", type=float, default=0.0)
    ap.add_argument("--delta-sweep", nargs=3, type=float, metavar=("MIN", "MAX", "PAS"))
    ap.add_argument("--compensation", choices=("none", "points", "points2d"), default="none")
    ap.add_argument("--sens", choices=("croissant", "decroissant"), default="croissant")
    ap.add_argument("--couture", type=float, default=180.0)
    ap.add_argument("--scans", choices=("all", "rotation"), default="all")
    ap.add_argument("--wmin", type=float, default=0.4)
    ap.add_argument("--gate", type=float, default=0.15)
    ap.add_argument("--figure")
    ap.add_argument("--sortie")
    args = ap.parse_args()

    z, p = charger(Path(args.scan), Path(args.poses))
    murs = json.loads(Path(args.murs).read_text(encoding="utf-8"))["murs"]
    print(f"{len(murs)} murs, scans={args.scans}, compensation={args.compensation}, "
          f"delta={args.delta:+.3f} s, sens={args.sens}, couture={args.couture:.0f}°")

    if args.delta_sweep:
        mini, maxi, pas = args.delta_sweep
        deltas = np.round(np.arange(mini, maxi + 0.5 * pas, pas), 4)
        courbe = []
        for d in deltas:
            c, _ps = mesure(z, p, murs, float(d), args.compensation, args.sens,
                            args.couture, args.gate, args.scans, args.wmin, args.imu)
            r = agreger(resume(c))
            courbe.append({"delta": float(d), **{k: (v["g1_cm"] if isinstance(v, dict) else v)
                                                 for k, v in r.items()}})
            print(f"  delta {d:+.2f} : G1 arret {r['arret']['g1_cm']} / rotation "
                  f"{r['rotation']['g1_cm']}")
        vals = [(c["rotation"], c["delta"]) for c in courbe if c["rotation"] is not None]
        best = min(vals) if vals else (None, None)
        out = {"mode": "balayage", "courbe": courbe,
               "meilleur_rotation": {"delta": best[1], "g1_cm": best[0]},
               "valeur_a_delta_zero": next((c["rotation"] for c in courbe
                                            if abs(c["delta"]) < 1e-9), None)}
        if args.sortie:
            Path(args.sortie).write_text(json.dumps(out, indent=1), encoding="utf-8")
        if args.figure:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(figsize=(9, 5))
            ax.plot([c["delta"] for c in courbe], [c["rotation"] for c in courbe],
                    "o-", label="G1 en rotation (|w| > 0,4 rad/s)")
            arret = [c["arret"] for c in courbe]
            if all(v is not None for v in arret):
                ax.plot([c["delta"] for c in courbe], arret, "s--", label="G1 à l'arrêt")
            ax.axvline(0.0, color="0.5", lw=1)
            if best[1] is not None:
                ax.axvline(best[1], color="tab:red", ls=":", lw=1.2,
                           label=f"minimum {best[1]:+.2f} s")
            ax.set_xlabel("décalage temporel delta (s)")
            ax.set_ylabel("G1 (cm)")
            ax.grid(alpha=0.3)
            ax.legend(fontsize=9)
            ax.set_title("E2 — G1 en fonction du décalage d'horodatage")
            fig.tight_layout()
            fig.savefig(args.figure, dpi=130)
            print(f"figure : {args.figure}")
        return 0

    c, ps = mesure(z, p, murs, args.delta, args.compensation, args.sens, args.couture,
                   args.gate, args.scans, args.wmin, args.imu)
    res = resume(c)
    glob = agreger(res)
    dec = decomposition(ps)
    for mid, tr in dec.items():
        print(f"  {mid} décomposition : " + " | ".join(
            f"{nom} intra {v['g1_intra_cm']:.2f} / inter {v['g1_inter_cm']:.2f} cm "
            f"({v['n_scans']} scans)" if v.get('g1_intra_cm') is not None else f"{nom} —"
            for nom, v in tr.items()))
    for mid, tr in res.items():
        print(f"  {mid} : " + " | ".join(
            f"{nom} {v['g1_cm']:.2f} cm (n={v['n']})" if v["g1_cm"] is not None
            else f"{nom} —" for nom, v in tr.items()))
    print(f"  global : arret {glob['arret']['g1_cm']} cm | moyen {glob['moyen']['g1_cm']} cm | "
          f"rotation {glob['rotation']['g1_cm']} cm | rapport "
          f"{glob['rapport_rotation_sur_arret']}")
    if args.sortie:
        Path(args.sortie).write_text(json.dumps(
            {"parametres": vars(args), "par_mur": res, "global": glob,
             "decomposition": dec}, indent=1,
            default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
