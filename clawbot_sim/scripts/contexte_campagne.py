#!/usr/bin/env python3
"""Fige le contexte d'une campagne : contexte_campagne.py <repertoire> [image]"""
import json
import os
import pathlib
import subprocess
import sys

RACINE = pathlib.Path(__file__).resolve().parents[2]


def cmd(*args):
    """Sortie texte d'une commande, ou None si elle est absente ou échoue."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def main():
    sortie = pathlib.Path(sys.argv[1])
    image = sys.argv[2] if len(sys.argv) > 2 else os.environ.get(
        'CLAWBOT_IMAGE_SIM', 'clawbot/lab-desktop:humble-urdf')
    paquets = cmd('docker', 'run', '--rm', '--entrypoint', 'dpkg-query', image, '-W',
                  'libignition-gazebo6', 'libignition-transport11')
    contexte = {
        'date': cmd('date', '-Is'),
        'commit': cmd('git', '-C', str(RACINE), 'rev-parse', 'HEAD'),
        'branche': cmd('git', '-C', str(RACINE), 'rev-parse', '--abbrev-ref', 'HEAD'),
        'fichiers_modifies': (cmd('git', '-C', str(RACINE), 'status', '--porcelain',
                                  '--untracked-files=no') or '').splitlines(),
        'image': image,
        'image_id': cmd('docker', 'image', 'inspect', '--format', '{{.Id}}', image),
        'paquets': (paquets or '').splitlines(),
        'gpu': cmd('nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'),
        'charge': cmd('cut', '-d', ' ', '-f1-3', '/proc/loadavg'),
        'conteneurs': (cmd('docker', 'ps', '--format', '{{.Names}} {{.Image}}') or '').splitlines(),
        'jeton_present': os.path.exists(
            os.environ.get('CLAWBOT_JETON_SIM', '/tmp/clawbot_sim_jeton')),
    }
    sortie.mkdir(parents=True, exist_ok=True)
    chemin = sortie / 'contexte.json'
    chemin.write_text(json.dumps(contexte, ensure_ascii=False, indent=2), encoding='utf-8')
    print(chemin)
    manque = [k for k in ('commit', 'image_id', 'gpu') if not contexte[k]]
    if manque or contexte['fichiers_modifies'] or not contexte['jeton_present']:
        print('CONTEXTE INCOMPLET :', manque, contexte['fichiers_modifies'],
              'jeton', contexte['jeton_present'], file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
