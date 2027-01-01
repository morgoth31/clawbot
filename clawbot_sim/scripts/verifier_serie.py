#!/usr/bin/env python3
"""Juge une série. Code 0 seulement si TOUS les essais attendus sont CONFORMES.

  verifier_serie.py .campagne/ref-01 --attendus 10 --axe dx --consigne 0.30 --bornes 0.27 0.33
  ... --comparer .campagne/factice-01 --attendus-comparer 5 --nb 5
"""
import argparse
import json
import math
import pathlib
import re
import statistics
import sys

SCAN_MIN_HZ = 8.0
LATERAL_MAX_M = 0.02
ROTATION_MAX_RAD = math.radians(2.0)
ECART_MODES_MAX_PCT = 5.0
TRIPLET = re.compile(r'^\s*\[(-?\d+\.\d+) (-?\d+\.\d+) (-?\d+\.\d+)\]\s*$', re.M)


def pose_depuis_sortie(texte):
    """Pose de `ign model -m clawbot -p` : deux lignes [x y z] puis [roll pitch yaw]."""
    t = TRIPLET.findall(texte or '')
    if len(t) < 2:
        return None
    return dict(zip(('x', 'y', 'z', 'roll', 'pitch', 'yaw'), map(float, t[0] + t[1])))


def _json(chemin):
    try:
        return json.loads(chemin.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _pose(chemin):
    try:
        return pose_depuis_sortie(chemin.read_text(encoding='utf-8', errors='replace'))
    except OSError:
        return None


def charger(dossier):
    return {'meta': _json(dossier / 'meta.json'), 'scenario': _json(dossier / 'scenario.json'),
            'mouvement': _json(dossier / 'mouvement.json'),
            'avant': _pose(dossier / 'pose_avant.txt'), 'apres': _pose(dossier / 'pose_apres.txt')}


def juger(axe, bornes, essai):
    """(statut, motifs, valeurs). Mesure manquante = INDETERMINE ; critère raté = NON_CONFORME."""
    manque, rate = [], []
    meta = essai.get('meta') or {}
    scenario = essai.get('scenario') or {}
    mvt = essai.get('mouvement') or {}
    mesure, goal = scenario.get('mesure') or {}, scenario.get('goal') or {}
    cle = {'dx': 'deplacement_x_m', 'dy': 'deplacement_y_m', 'dyaw': 'rotation_rad'}[axe]
    valeur = mesure.get(cle)

    def controle(nom, lu, ok):
        if lu is None:
            manque.append(f'{nom} absent')
        elif not ok(lu):
            rate.append(f'{nom}={lu}')

    controle('code_sortie', meta.get('code_sortie'), lambda v: v == 0)
    controle('goal accepté', goal.get('accepte'), lambda v: v is True)
    # ExecuteSkill.action : OUTCOME_SUCCEEDED = 0 et error_code vide. Ce n'est pas GoalStatus (4).
    controle('outcome', goal.get('outcome'), lambda v: v == 0)
    controle('error_code', goal.get('code'), lambda v: v == '')
    controle(axe, valeur, lambda v: bornes[0] - 1e-9 <= v <= bornes[1] + 1e-9)
    if axe != 'dyaw':
        travers = 'deplacement_y_m' if axe == 'dx' else 'deplacement_x_m'
        controle('écart transversal', mesure.get(travers), lambda v: abs(v) <= LATERAL_MAX_M)
        controle('rotation', mesure.get('rotation_rad'), lambda v: abs(v) <= ROTATION_MAX_RAD)
    controle('scan_hz', mvt.get('scan_hz'), lambda v: v >= SCAN_MIN_HZ)
    controle('rtf', mvt.get('rtf'), lambda v: v > 0)
    controle('editeurs_min', mvt.get('editeurs_min'), lambda v: v == 1)
    controle('editeurs_max', mvt.get('editeurs_max'), lambda v: v == 1)
    controle('consigne finale nulle', mvt.get('consigne_finale_nulle'), lambda v: v is True)
    ecart_pose = None
    if meta.get('backend') == 'sim':
        a, b = essai.get('avant'), essai.get('apres')
        if not a or not b:
            manque.append('pose Gazebo absente')
        else:
            # Contrôle de transmission seulement : /odom est déjà la pose Gazebo.
            delta = {'dx': b['x'] - a['x'], 'dy': b['y'] - a['y'], 'dyaw': math.atan2(
                math.sin(b['yaw'] - a['yaw']), math.cos(b['yaw'] - a['yaw']))}[axe]
            ecart_pose = round(delta - valeur, 4) if valeur is not None else None
    # Un critère raté prime ; un essai interrompu (code non nul) est un échec, pas un doute.
    statut = 'NON_CONFORME' if rate else 'INDETERMINE' if manque else 'CONFORME'
    return statut, rate + manque, {
        'valeur': valeur, 'scan_hz': mvt.get('scan_hz'), 'rtf': mvt.get('rtf'),
        'duree_s': meta.get('duree_s'), 'ecart_pose_odom': ecart_pose,
        'backend': meta.get('backend'), 'etape': meta.get('derniere_etape')}


def statistiques(valeurs):
    v = [x for x in valeurs if isinstance(x, (int, float)) and not isinstance(x, bool)]
    if not v:
        return {'n': 0}
    return {'n': len(v), 'moyenne': round(statistics.fmean(v), 5),
            'ecart_type': round(statistics.stdev(v), 5) if len(v) > 1 else None,
            'min': min(v), 'max': max(v)}


def juger_serie(serie, attendus, axe, bornes, nb=None):
    lignes = []
    for i in range(1, attendus + 1):       # un essai absent est compté, pas ignoré
        d = pathlib.Path(serie) / f'essai-{i:02d}'
        lignes.append((d.name, *juger(axe, bornes, charger(d))))
    return lignes[:nb] if nb else lignes


def main():
    p = argparse.ArgumentParser()
    p.add_argument('serie')
    p.add_argument('--attendus', type=int, required=True)
    p.add_argument('--axe', choices=('dx', 'dy', 'dyaw'), required=True)
    p.add_argument('--consigne', type=float, required=True)
    p.add_argument('--bornes', type=float, nargs=2, required=True)
    p.add_argument('--comparer')
    p.add_argument('--attendus-comparer', type=int, default=5)
    p.add_argument('--nb', type=int)
    a = p.parse_args()
    if a.attendus < 1 or not a.bornes[0] <= a.consigne <= a.bornes[1]:
        p.error('attendus doit être >= 1 et la consigne doit être entre les bornes')
    lignes = juger_serie(a.serie, a.attendus, a.axe, a.bornes, a.nb)
    for nom, statut, motifs, v in lignes:
        ecart = None if v['valeur'] is None else v['valeur'] - a.consigne
        affiche = '-' if ecart is None else (f'{math.degrees(ecart):+.2f} deg' if a.axe == 'dyaw'
                                             else f'{100 * ecart:+.2f} cm')
        print(f"{nom} {statut:<12} valeur={v['valeur']} ecart={affiche} scan={v['scan_hz']} "
              f"rtf={v['rtf']} {'; '.join(motifs)}")
    comptes = {s: sum(1 for l in lignes if l[1] == s)
               for s in ('CONFORME', 'NON_CONFORME', 'INDETERMINE')}
    bilan = {'serie': a.serie, 'axe': a.axe, 'consigne': a.consigne, 'bornes': a.bornes,
             'attendus': len(lignes), 'comptes': comptes,
             'essais': [dict(v, essai=n, statut=s, motifs=m) for n, s, m, v in lignes],
             'statistiques': {k: statistiques([l[3][k] for l in lignes])
                              for k in ('valeur', 'scan_hz', 'rtf', 'duree_s')}}
    ok = comptes['CONFORME'] == len(lignes)
    if a.comparer:
        autres = juger_serie(a.comparer, a.attendus_comparer, a.axe, a.bornes)
        ma = bilan['statistiques']['valeur'].get('moyenne')
        sb = statistiques([l[3]['valeur'] for l in autres])
        backends = [{l[3]['backend'] for l in g} for g in (lignes, autres)]
        pct = round(100 * (sb['moyenne'] - ma) / ma, 2) if ma and sb['n'] else None
        # Deux backends différents, sinon on compare la simulation à elle-même.
        valide = (backends == [{'sim'}, {'hil'}] and all(l[1] == 'CONFORME' for l in autres)
                  and pct is not None and abs(pct) <= ECART_MODES_MAX_PCT)
        bilan['comparaison'] = {'autre': sb, 'ecart_pct': pct, 'valide': valide,
                                'backends': [sorted(map(str, b)) for b in backends]}
        print('comparaison', bilan['comparaison'])
        ok = ok and valide
    bilan['critere_atteint'] = ok
    nom = 'comparaison.json' if a.comparer else 'bilan.json'
    (pathlib.Path(a.serie) / nom).write_text(
        json.dumps(bilan, ensure_ascii=False, indent=2), encoding='utf-8')
    print(comptes, 'CRITERE ATTEINT' if ok else 'CRITERE NON ATTEINT')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
