#!/usr/bin/env python3
"""Séance au sol : mesurer si l'épaisseur des murs vient du local ou du global.

Deux temps, une commande :

    outils/seance_sol.py --enregistrer --sortie <dossier>     # gestes bornés + bag
    outils/seance_sol.py --analyser <dossier>                 # murs, G1 local et global, rapport

Le choix des murs est **automatique** (Hough + moindres carrés sur les scans à l'arrêt), avec une
figure de contrôle : sur une séance de calibration, ce qui compte est la comparaison local/global
sur les mêmes droites, pas l'identité exacte du mur. La figure reste jointe pour vérification
humaine a posteriori.

Le plan de gestes vise trois régimes de rotation (arrêt, ≈0,10, ≈0,25 rad/s) plus des translations
et des mélanges : c'est la variable de l'expérience J5.
"""
from __future__ import annotations

import argparse
import json
import math
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[4]
OUTILS = Path(__file__).resolve().parent
for _p in (str(RACINE), str(OUTILS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# (vx m/s, wz rad/s, durée s, libellé) — trois régimes de rotation, puis translations et mélanges
PLAN = [
    # cinq régimes de rotation, deux sens chacun : c'est la variable de l'expérience
    (0.000, +0.05, 3.0, "rot 0,05 sens 1"),
    (0.000, -0.05, 3.0, "rot 0,05 sens 2"),
    (0.000, +0.10, 3.0, "rot 0,10 sens 1"),
    (0.000, -0.10, 3.0, "rot 0,10 sens 2"),
    (0.000, +0.15, 2.5, "rot 0,15 sens 1"),
    (0.000, -0.15, 2.5, "rot 0,15 sens 2"),
    (0.000, +0.20, 2.0, "rot 0,20 sens 1"),
    (0.000, -0.20, 2.0, "rot 0,20 sens 2"),
    (0.000, +0.25, 2.0, "rot 0,25 sens 1"),
    (0.000, -0.25, 2.0, "rot 0,25 sens 2"),
    # translations et mélanges : la translation, elle aussi, doit être couverte
    (0.040, 0.000, 2.0, "translation avant"),
    (-0.040, 0.000, 2.0, "translation arrière"),
    (0.055, 0.000, 2.0, "translation avant rapide"),
    (0.040, +0.20, 2.0, "mélange avant + 0,20"),
    (-0.040, -0.20, 2.0, "mélange arrière - 0,20"),
    (0.000, 0.000, 0.0, "arrêt de référence"),
]
TOPICS = ["/scan", "/odom", "/odom_raw", "/imu/data_raw", "/tf", "/tf_static", "/cmd_vel_safe"]


def enregistrer(sortie: Path, domaine: str, pause: float) -> int:
    from bridge_mcp.ros_layer import RosLayer

    bag = sortie / "bag"
    if bag.exists():
        print("REFUS : %s existe déjà" % bag, file=sys.stderr)
        return 2
    cmd = ("source /opt/ros/humble/setup.bash >/dev/null 2>&1 && exec ros2 bag record -o %s %s"
           % (bag, " ".join(TOPICS)))
    rec = subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,
                           env={**__import__("os").environ, "ROS_DOMAIN_ID": domaine})
    time.sleep(12)
    if rec.poll() is not None:
        print("REFUS : enregistrement non démarré", file=sys.stderr)
        return 2

    couche = RosLayer(domain_id=domaine, timeout=40.0)
    try:
        print("arrêt de référence : 20 s sans consigne")
        time.sleep(20)
        for i, (vx, wz, duree, libelle) in enumerate(PLAN, 1):
            if duree <= 0:
                continue
            print("%2d/%d  %-26s vx %+0.3f wz %+0.3f  %.1f s"
                  % (i, len(PLAN), libelle, vx, wz, duree))
            try:
                couche.move_base(vx, wz, duree)
            except Exception as exc:                       # noqa: BLE001
                print("   REFUS :", exc)
            time.sleep(pause)
        print("arrêt final : 15 s")
        time.sleep(15)
    finally:
        rec.send_signal(signal.SIGINT)
        rec.wait(timeout=90)
        time.sleep(3)
    print("bag :", bag)
    return 0


def analyser(dossier: Path, fenetre: float, gate: float) -> int:
    import extraire_bag
    import murs_reference as mr
    from droiture_locale import g1_local_scan
    import mesure_murs as mm

    bag = dossier / "bag"
    donnees = dossier / "donnees"
    if not (donnees / "scan.npz").exists():
        argv = sys.argv
        sys.argv = ["extraire_bag", "--bag", str(bag), "--out", str(donnees)]
        try:
            extraire_bag.main()
        finally:
            sys.argv = argv

    z, p = mm.charger(donnees / "scan.npz", donnees / "poses.csv")

    # ── murs : accumulés sur les scans lents, raffinés par moindres carrés ────────────
    nuage = mr.nuage_odom(z, p, 0.1, 5)
    thetas, accum, rmax = mr.hough(nuage)
    candidats = mr.pics(thetas, accum, rmax, 0.01)
    murs = []
    for c in candidats:
        if len(murs) == 3:
            break
        if c["support"] < 400:
            continue
        th = np.array([np.cos(c["theta"]), np.sin(c["theta"])])
        d = nuage @ th - c["rho"]
        inl = nuage[np.abs(d) < gate]
        if inl.shape[0] < 400:
            continue
        a_, b_ = inl[np.argmin(inl @ th)], inl[np.argmax(inl @ th)]
        if np.linalg.norm(b_ - a_) < 1.0:
            continue
        if any(abs(abs(np.dot(np.array(m["normale"]), th)) - 1) < 0.02
               and abs(c["rho"] - m["rho"]) < 0.10 for m in murs):
            continue
        r = mr.raffiner(nuage, a_, b_, gate)
        if r["longueur_m"] < 1.0:
            continue
        # doublon ? la même paroi peut sortir deux fois du Hough à quelques centimètres près
        if any(abs(abs(np.dot(np.array(m["normale"]), np.array(r["normale"]))) - 1) < 0.02
               and abs(r["rho"] - m["rho"]) < 0.15 for m in murs):
            continue
        r["id"] = "R%d" % (len(murs) + 1)
        murs.append(r)
    if len(murs) < 3:
        print("REFUS : %d mur(s) seulement — séance inexploitable" % len(murs), file=sys.stderr)
        return 2
    (dossier / "murs_reference.json").write_text(
        json.dumps({"repere": "odom", "choix": "automatique (Hough + TLS)", "murs": murs},
                   indent=1), encoding="utf-8")

    # ── G1 global (droite figée) et G1 local (fenêtre dans un même scan) ──────────────
    # une tranche par régime commandé, plus l'arrêt : on obtient une courbe, pas un rapport
    tranches = (("arret", 0.0, 0.035),
                ("w05", 0.035, 0.075), ("w10", 0.075, 0.125), ("w15", 0.125, 0.175),
                ("w20", 0.175, 0.225), ("w25", 0.225, 9.0))
    mm.TRANCHES = tranches          # même découpage pour les deux mesures
    compteur, _ = mm.mesure(z, p, murs, 0.0, "none", "croissant", 180.0, 0.15, "all", 0.4, None)
    res_global = mm.resume(compteur)

    def pooler(res, tranches):
        """Écart-type poolé par tranche, pondéré par le nombre d'impacts."""
        out = {}
        for nom, _lo, _hi in tranches:
            poids, somme, carre = 0, 0.0, 0.0
            for tr in res.values():
                v = tr[nom]
                if v["n"] < 3 or v["g1_cm"] is None:
                    continue
                n = v["n"]
                poids += n
                somme += n * v["biais_cm"]
                carre += n * (v["g1_cm"] ** 2 + v["biais_cm"] ** 2)
            if poids:
                moy = somme / poids
                out[nom] = {"n": poids,
                            "g1_cm": float(np.sqrt(max(0.0, carre / poids - moy ** 2))),
                            "biais_cm": float(moy)}
            else:
                out[nom] = {"n": 0, "g1_cm": None, "biais_cm": None}
        return out

    glob = pooler(res_global, tranches)

    t_scan = z["stamps"]
    wz = np.abs(np.interp(t_scan, p[:, 0], p[:, 4]))
    yaw = np.interp(t_scan, p[:, 0], np.unwrap(p[:, 3]))
    pxo = np.interp(t_scan, p[:, 0], p[:, 1])
    pyo = np.interp(t_scan, p[:, 0], p[:, 2])
    thetas = float(z["angle_min"]) + float(z["angle_increment"]) * np.arange(z["ranges"].shape[1])
    locaux = {m["id"]: {n: [] for n, _, _ in tranches} for m in murs}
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
        nom = next((n for n, lo, hi in tranches if lo <= wz[k] < hi), None)
        if nom is None:
            continue
        for m in murs:
            v = g1_local_scan(qx, qy, m, fenetre, 0.10)
            if v is not None:
                locaux[m["id"]][nom].append(v)

    res_local = {mid: {n: (float(np.median(v)) if v else None, len(v))
                       for n, v in tr.items()} for mid, tr in locaux.items()}

    lignes = ["# Séance au sol — G1 local contre G1 global", "",
              "## G1 global (droite figée, gate 15 cm)", "",
              "| mur | arrêt | 0,05 | 0,10 | 0,15 | 0,20 | 0,25 |",
              "|---|---|---|---|---|---|---|"]
    for mid, tr in res_global.items():
        lignes.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            mid, *[("%.2f cm" % tr[n]["g1_cm"]) if tr[n]["g1_cm"] is not None else "—"
                   for n in ("arret", "w05", "w10", "w15", "w20", "w25")]))
    lignes += ["", "| **poolé** | %s | %s | %s | %s | %s | %s |" % tuple(
        ("%.2f" % glob[n]["g1_cm"]) if glob[n]["g1_cm"] is not None else "—"
        for n in ("arret", "w05", "w10", "w15", "w20", "w25")),
        "", "## G1 local (fenêtre %.2f m dans un même scan)" % fenetre, "",
        "| mur | arrêt | 0,05 | 0,10 | 0,15 | 0,20 | 0,25 |",
        "|---|---|---|---|---|---|---|"]
    for mid, tr in res_local.items():
        lignes.append("| %s | %s |" % (mid, " | ".join(
            ("%.2f cm (%d)" % tr[n]) if tr[n][0] is not None else "—"
            for n in ("arret", "w05", "w10", "w15", "w20", "w25"))))

    def rapport(tr, a, b):
        va, vb = tr[a][0], tr[b][0]
        return (vb / va) if (va and vb) else None

    lignes += ["", "## Rapports", ""]
    for mid, tr in res_local.items():
        lignes.append("- G1 **local** %s : arrêt -> 0,25 = %s (détail %s)"
                      % (mid, ("%.2f" % rapport(tr, "arret", "w25")) if rapport(tr, "arret", "w25") else "—",
                         ", ".join(("%.2f" % tr[n][0]) if tr[n][0] is not None else "—"
                                   for n in ("arret", "w05", "w10", "w15", "w20", "w25"))))
    ra = glob["arret"]["g1_cm"]
    rp = glob["w25"]["g1_cm"]
    lignes.append("- G1 **global** poolé : arrêt -> 0,25 = %s"
                  % (("%.2f" % (rp / ra)) if (ra and rp) else "—"))
    lignes += ["", "Rappel de la fiche J5 : local < 1,3 et global > 2 -> H6 confirmée "
                   "(glissement sur un mur non plan) ; local > 2 -> mesure dégradée sous rotation."]

    (dossier / "rapport.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    (dossier / "rapport.json").write_text(json.dumps(
        {"global": glob, "global_par_mur": res_global,
         "local": {k: {n: {"median_cm": v[0], "n": v[1]} for n, v in t.items()}
                   for k, t in res_local.items()}}, indent=1), encoding="utf-8")
    print("\n".join(lignes))
    print("\nrapport :", dossier / "rapport.md")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sortie")
    ap.add_argument("--enregistrer", action="store_true",
                    help="enregistre et joue le plan de gestes (comportement par défaut)")
    ap.add_argument("--analyser", nargs="?", const="", default=None)
    ap.add_argument("--domaine", default="28")
    ap.add_argument("--pause", type=float, default=3.0)
    ap.add_argument("--fenetre", type=float, default=0.30)
    ap.add_argument("--gate", type=float, default=0.06)
    args = ap.parse_args()

    if args.analyser is not None:
        return analyser(Path(args.analyser or args.sortie), args.fenetre, args.gate)
    if not args.sortie:
        ap.error("--sortie ou --analyser est requis")
    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    return enregistrer(sortie, args.domaine, args.pause)


if __name__ == "__main__":
    sys.exit(main())
