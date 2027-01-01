#!/usr/bin/env python3
# Copyright 2026 Clawbot — Apache-2.0
"""Verifie le critere de l'etape 1 : aucune variable AJOUTEE apres la naissance des fils.

Lit le journal produit par clawbot_sim/docker/journal_env.c (LD_PRELOAD). Une ligne = un evenement :
  139 pid=32 tid=32 fils=7 setenv-ajoute(SDF_PATH) existait=0 valeur=""

Critere : dans le processus serveur (celui qui ecrit SDF_PATH), aucun setenv-ajoute/putenv-ajoute
avec fils >= 2. Un ajout avant la naissance des fils est hors du danger : signale, pas penalise.
Code de sortie 0 si le critere tient, 1 sinon.
"""
import re
import sys

LIGNE = re.compile(
    r'^(?P<ms>\d+) pid=(?P<pid>\d+) tid=(?P<tid>\d+) fils=(?P<fils>\d+) '
    r'(?P<action>setenv-ajoute|setenv-remplace|putenv-ajoute|putenv-remplace|unsetenv)'
    r'\((?P<var>[^)]*)\)')


def evenements(texte):
    sortie = []
    for ligne in texte.splitlines():
        trouve = LIGNE.match(ligne)
        if trouve:
            sortie.append({
                'pid': int(trouve.group('pid')),
                'fils': int(trouve.group('fils')),
                'action': trouve.group('action'),
                'variable': trouve.group('var'),
                'ligne': ligne,
            })
    return sortie


def pid_serveur(evts, _texte=None):
    """Le serveur est le processus qui ecrit SDF_PATH (aucun autre ne le fait)."""
    for evt in evts:
        if evt['variable'] in ('SDF_PATH', 'IGN_FILE_PATH'):
            return evt['pid']
    return None


def verdict(evts, pid):
    if pid is None:
        return False, "aucun processus n'ecrit SDF_PATH : le journal ne couvre pas le serveur", []
    coupables = [e for e in evts
                 if e['pid'] == pid and e['action'].endswith('ajoute') and e['fils'] >= 2]
    avant = [e for e in evts
             if e['pid'] == pid and e['action'].endswith('ajoute') and e['fils'] < 2]
    if coupables:
        return False, f'{len(coupables)} ajout(s) apres la naissance des fils', coupables
    return True, ('aucun ajout apres la naissance des fils'
                  f' ({len(avant)} ajout(s) avant, hors danger)'), avant


def main():
    if len(sys.argv) != 2:
        print('usage : verifier_journal_env.py <journal>', file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding='utf-8', errors='replace') as fichier:
        texte = fichier.read()
    evts = evenements(texte)
    pid = pid_serveur(evts)
    ok, message, details = verdict(evts, pid)
    print(f'processus serveur : pid={pid}')
    for evt in evts:
        if evt['pid'] == pid:
            print(f"  fils={evt['fils']:>2} {evt['action']:<17} {evt['variable']}")
    print(('CRITERE TENU : ' if ok else 'CRITERE NON TENU : ') + message)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
