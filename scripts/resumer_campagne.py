#!/usr/bin/env python3
"""Résume une campagne : mesures comparées aux critères, sans interprétation.

Un fichier absent donne « pas de mesure », jamais « conforme ».
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ARRET_MAX_S, GLISSE_MAX_M, ECART_BUT_M = 1.0, 0.005, 0.15


def lire(chemin: Path):
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def navigation(d):
    r = lire(d / "nav" / "nav_s1.json")
    if not r or not r.get("buts"):
        return None, "pas de mesure"
    buts = [b for b in r["buts"] if b.get("outcome") == 0 and (b.get("ecart_m") or 9) <= ECART_BUT_M]
    annules = sum(b.get("outcome") == 2 for b in r["annulations"])
    arrets = sum(b.get("outcome") == 1 for b in r["arrets"])
    hors = r.get("hors_piece") or {}
    refuse = hors.get("outcome") not in (0, None) and hors.get("code") != "ESTOP_LATCHED"
    return (len(buts) == len(r["buts"]) == 10 and annules == arrets == 3 and refuse,
            f"buts {len(buts)}/{len(r['buts'])}, annulations {annules}/3, arrêts {arrets}/3, "
            f"hors pièce {'refusé' if refuse else 'NON refusé'} ({hors.get('code')})")


def angles(essais):
    return [(e.get("servo6") or {}).get("deux_secondes_apres") for e in essais]


def pince(d):
    r = lire(d / "pince" / "p508.json")
    if not r or not r.get("avec_balle"):
        return None, "pas de mesure"
    tenues = [e for e in r["avec_balle"] if e.get("tenu")]
    perdues = [e for e in r["avec_balle"] if e.get("tenu") is False]
    a, v, p = angles(tenues), angles(r["a_vide"]), angles(perdues)
    if None in a + v or not a or not v:
        return None, f"tenues {len(tenues)}/10, angles incomplets : {a} / {v}"
    distinct = min(v) - max(a) >= 5 and all(x is not None and x > max(a) for x in p)
    return (len(tenues) >= 9 and len(v) == 10 and distinct,
            f"tenues {len(tenues)}/10 ; servo 6 tenue {min(a)}-{max(a)}, à vide {min(v)}-{max(v)}"
            + (f", perdue {p}" if p else ""))


def coupure(d):
    r = [lire(d / "coupure" / f"mcu-coupure-{i}.json") for i in (1, 2, 3)]
    r = [x for x in r if x]
    if not r:
        return None, "pas de mesure"
    bons = [x for x in r if x["s1_tue"] and x["glissement_apres_arret_m"] <= GLISSE_MAX_M
            and x["delai_arret_s"] <= ARRET_MAX_S]
    return len(bons) == 3, f"{len(bons)}/3 ; délais {[x['delai_arret_s'] for x in r]} s"


def hil(d):
    lat, tra = lire(d / "hil" / "latence.json"), lire(d / "hil" / "trajets.json")
    cou = [lire(d / "hil" / f"coupure-{i}.json") for i in (1, 2, 3)]
    if not (lat or tra or any(cou)):
        return None, "pas de mesure"
    bons = sum(bool(c and c.get("conforme")) for c in cou)
    image = (lire(d / "hil" / "image-robot.json") or {}).get("image_robot", "?")
    texte = (f"latence {(lat or {}).get('aller_retour_ms')} ms, pertes {(lat or {}).get('pertes_pct')} %, "
             f"cadences {(lat or {}).get('cadences_hz')} ; "
             f"trajets {(tra or {}).get('conformes')}/{(tra or {}).get('total')} ; coupures {bons}/3, "
             f"délais {[c.get('delai_arret_s') for c in cou if c]} s ; image {image}")
    return bool(lat and lat["conforme"] and tra and tra["conformes"] == tra["total"] and bons == 3), texte


def main() -> int:
    d = Path(sys.argv[1])
    etapes = {}
    if (d / "etapes.txt").exists():
        for ligne in (d / "etapes.txt").read_text().split("\n"):
            if ligne:
                nom, code, duree = ligne.split()
                etapes[nom] = (int(code), int(duree))
    print(f"# Campagne {d.name.removeprefix('campagne-')}\n")
    print("| Étape | Verdict | Mesures | Code | Durée |\n|---|---|---|---|---|")
    if "tests" in etapes:
        code, duree = etapes["tests"]
        print(f"| tests | {'conforme' if code == 0 else 'NON CONFORME'} | voir `tests/journal.txt` "
              f"| {code} | {duree // 60} min |")
    for nom, lecture in (("pince", pince), ("nav", navigation), ("coupure", coupure), ("hil", hil)):
        if nom not in etapes:
            continue
        code, duree = etapes[nom]
        try:
            bon, texte = lecture(d)
        except (KeyError, TypeError, ValueError) as erreur:
            bon, texte = None, f"résultat illisible : {type(erreur).__name__} {erreur}"
        verdict = {True: "conforme", False: "NON CONFORME", None: "PAS DE MESURE"}[bon]
        print(f"| {nom} | {verdict} | {texte} | {code} | {duree // 60} min |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
