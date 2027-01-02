"""P4-03 : la portée minimale de l'Astra est un argument du générateur, pas une constante.

Le contrôle porte sur le texte du SDF, sans lancer Gazebo : on part d'un fragment qui
ressemble à ce que produit `ign sdf -p` (sensor astra + clip), on applique le réglage, et on
vérifie que seul le `<near>` de l'Astra change.
"""
import importlib.util
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
CHEMIN = RACINE / "clawbot_sim/scripts/generer_modele.py"


def _module():
    spec = importlib.util.spec_from_file_location("generer_modele", CHEMIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SDF = """<?xml version="1.0"?><sdf version="1.8"><model name="clawbot"><link name="lien">
  <sensor name="astra_rgb" type="camera"><camera><clip><near>0.1</near><far>8</far></clip></camera></sensor>
  <sensor name="astra" type="depth_camera"><camera><clip>
            <near>0.1</near>
            <far>8.0</far>
          </clip></camera></sensor>
</link></model></sdf>"""


def test_le_near_de_lastra_devient_la_portee_demandee(tmp_path):
    module = _module()
    fichier = tmp_path / "modele.sdf"
    fichier.write_text(SDF, encoding="utf-8")
    module._regler_portee_astra(str(fichier), 1.15)
    texte = fichier.read_text(encoding="utf-8")
    assert "<near>1.150</near>" in texte


def test_la_camera_rgb_n_est_pas_touchee(tmp_path):
    module = _module()
    fichier = tmp_path / "modele.sdf"
    fichier.write_text(SDF, encoding="utf-8")
    module._regler_portee_astra(str(fichier), 1.15)
    texte = fichier.read_text(encoding="utf-8")
    assert texte.count("<near>0.1</near>") == 1, "seule la caméra de profondeur est visée"


def test_un_sdf_sans_astra_est_refuse(tmp_path):
    """Ne rien trouver doit échouer : un réglage silencieusement inappliqué serait pire."""
    module = _module()
    fichier = tmp_path / "modele.sdf"
    fichier.write_text("<sdf><model name=\"x\"/></sdf>", encoding="utf-8")
    try:
        module._regler_portee_astra(str(fichier), 1.15)
    except SystemExit:
        return
    raise AssertionError("un SDF sans Astra doit lever")


def test_le_defaut_correspond_au_contrat():
    source = CHEMIN.read_text(encoding="utf-8")
    assert 'default=1.15' in source
    assert "--portee-min-astra" in source


def test_cote_robot_sans_sdf_ni_ign(tmp_path, monkeypatch):
    """L'image du robot n'a pas `ign` : le demander arrêtait tout le côté robot du HIL."""
    module, appels = _module(), []

    def faux_run(commande, **_):
        appels.append(commande[0])

    monkeypatch.setattr(module, "_commande", lambda nom: nom)
    monkeypatch.setattr(module.subprocess, "run", faux_run)
    assert module.main(["--sortie", str(tmp_path), "--sans-sdf"]) == 0
    assert appels == ["xacro"] and not (tmp_path / "modele.sdf").exists()
