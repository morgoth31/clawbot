"""Contrat de la frontière matérielle — vérification exécutable.

Le contrat est écrit dans `docs/architecture/frontiere-materielle.md`. Ce test ne le paraphrase
pas : il lit les tableaux du document et les confronte au code, puis, si un graphe ROS vit, aux
éditeurs réellement présents.

Ce que le test sait faire, et ce qu'il ne sait pas :

- il vérifie qu'une **sortie** n'a pas d'éditeur hors de la chaîne autorisée — c'est la règle
  qui rend la sûreté vérifiable ;
- il vérifie que chaque sujet du contrat est réellement produit quelque part (code ou pont) ;
- il **ne prétend pas** décider seul qu'un éditeur unique l'est à l'exécution : cela dépend du
  mode. Le contrôle « un seul éditeur » n'est fait que sur un graphe vivant, et le test dit
  alors lequel des deux niveaux a tourné.
"""
from __future__ import annotations

import os
import re
import subprocess

import pytest

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRAT = os.path.join(RACINE, "docs", "architecture", "frontiere-materielle.md")

SORTIES = {"/cmd_vel_safe", "/arm/servo_cmd_safe"}

# Éditeurs tolérés par sortie. `/cmd_vel_safe` en admet deux dans le code : le réflexe, et
# l'arbitre historique dans son mode `avec_sortie_vitesse=True`, qui disparaît avec P2-01.
# Le contrat interdit un troisième.
EDITEURS_TOLERES = {
    "/cmd_vel_safe": {"reflex_translation_node.cpp", "arbitrator.py"},
    "/arm/servo_cmd_safe": {"arm_guard_node.py"},
}
EDITEURS_INTERDITS = ("joy_teleop", "clawbot_director", "clawbot_monitoring", "ros2_llm_bridge")


def _lignes_contrat():
    """Extrait (sujet, type, éditeur annoncé) des tableaux du document."""
    with open(CONTRAT, encoding="utf-8") as f:
        texte = f.read()
    entrees = []
    for ligne in texte.splitlines():
        if not ligne.startswith("| `/"):
            continue
        cellules = [c.strip() for c in ligne.strip("|").split("|")]
        if len(cellules) < 7:
            continue
        sujet = cellules[0].strip("`")
        premier = cellules[1].strip("`").split("`")[0].split()[0].rstrip("`")
        entrees.append((sujet, premier, cellules[6]))
    return entrees


def _fichiers():
    """(chemin relatif, contenu) du code de production : paquets, pas les scripts de mesure."""
    exclus = {"build", "install", "log", "docs", ".git", "__pycache__", "tests", "scripts",
              ".carto", ".campagne", ".github"}
    for racine, dossiers, fichiers in os.walk(RACINE):
        dossiers[:] = [d for d in dossiers
                       if d not in exclus and not d.startswith(".")]
        for nom in fichiers:
            if not nom.endswith((".py", ".cpp", ".hpp", ".h", ".yaml")):
                continue
            chemin = os.path.join(racine, nom)
            try:
                with open(chemin, encoding="utf-8", errors="replace") as f:
                    yield os.path.relpath(chemin, RACINE), f.read()
            except OSError:
                continue


def _producteurs(sujet, fichiers):
    """Fichiers qui créent un éditeur sur ce sujet, barre oblique initiale facultative."""
    nu = sujet.lstrip("/")
    trouve = []
    for chemin, contenu in fichiers:
        if not chemin.endswith((".py", ".cpp", ".hpp", ".h")):
            continue
        lignes = contenu.splitlines()
        for i, ligne in enumerate(lignes):
            if f'"{sujet}"' in ligne or f"'{sujet}'" in ligne \
                    or f'"{nu}"' in ligne or f"'{nu}'" in ligne:
                fenetre = "".join(lignes[max(0, i - 1):i + 1])
                if "create_publisher" in fenetre:
                    trouve.append(chemin)
                    break
    return trouve


def _pont_declare(sujet, fichiers):
    """Le pont Gazebo déclare-t-il ce sujet ? C'est un producteur légitime en simulation."""
    return any(chemin.endswith(".yaml") and f'"{sujet}"' in contenu
               for chemin, contenu in fichiers)


def test_le_contrat_existe_et_est_lisible():
    assert os.path.exists(CONTRAT), "le contrat de frontière matérielle est absent"
    entrees = _lignes_contrat()
    assert len(entrees) >= 10, f"contrat trop pauvre : {len(entrees)} sujets lus"
    assert SORTIES <= {s for s, _, _ in entrees}, "les deux sorties doivent figurer au contrat"


def test_les_sorties_n_ont_pas_d_editeur_hors_chaine():
    """Aucune sortie ne doit être publiée par un paquet qui n'est pas dans la chaîne de sûreté."""
    fichiers = list(_fichiers())
    for sujet in SORTIES:
        noms = {os.path.basename(c) for c in _producteurs(sujet, fichiers)}
        assert noms, f"{sujet} : aucun éditeur trouvé, le contrat est faux"
        assert noms <= EDITEURS_TOLERES[sujet], (
            f"{sujet} publié par {sorted(noms)} ; seuls {sorted(EDITEURS_TOLERES[sujet])} "
            "sont dans la chaîne de sûreté")
        for interdit in EDITEURS_INTERDITS:
            assert not any(interdit in c for c in _producteurs(sujet, fichiers)), (
                f"{interdit} publie {sujet} : c'est une sortie de S1")


def test_la_vitesse_reste_au_reflexe_et_le_bras_au_garde():
    """Le sens de la chaîne, nommément : S1 pour la base, le garde pour les servos."""
    fichiers = list(_fichiers())
    assert _producteurs("/cmd_vel_safe", fichiers)
    assert any(c.endswith("reflex_translation_node.cpp")
               for c in _producteurs("/cmd_vel_safe", fichiers)), \
        "le réflexe S1 doit être éditeur de /cmd_vel_safe"
    assert [os.path.basename(c) for c in _producteurs("/arm/servo_cmd_safe", fichiers)] \
        == ["arm_guard_node.py"], "arm_guard doit être le seul éditeur de /arm/servo_cmd_safe"


def test_chaque_sujet_du_contrat_est_produit():
    """Un sujet au contrat que rien ne produit est une ligne de documentation morte."""
    fichiers = list(_fichiers())
    manquants = []
    for sujet, _, _ in _lignes_contrat():
        if _producteurs(sujet, fichiers) or _pont_declare(sujet, fichiers):
            continue
        manquants.append(sujet)
    assert not manquants, f"sujets du contrat sans producteur : {manquants}"


def test_le_type_annonce_est_celui_du_code():
    fichiers = list(_fichiers())
    for sujet, type_msg, _ in _lignes_contrat():
        editeurs = [c for c in _producteurs(sujet, fichiers)]
        if not editeurs:
            continue
        attendu = type_msg.split("/")[-1]
        contenu = "".join(c for chemin, c in fichiers if chemin in editeurs)
        assert attendu in contenu, (
            f"{sujet} annoncé en {type_msg}, aucun éditeur ne mentionne {attendu}")


def test_deux_sources_de_verite_pour_l_odometrie_sont_refusees():
    """L'EKF est le seul à publier `odom -> base_footprint` hors mode factice."""
    with open(os.path.join(RACINE, "clawbot_sim", "launch", "sim.launch.py"),
              encoding="utf-8") as f:
        lancement = f.read()
    assert "ekf_filter_node" in lancement, "la simulation doit lancer l'EKF du robot"
    # tf_odom ne doit apparaître que dans la branche dégradée `odometrie:=pont`, jamais avec
    # l'EKF : deux écrivains du même lien TF donnent deux arbres déconnectés.
    assert "odometrie" in lancement, "la chaîne d'odométrie doit être un choix explicite"
    debut = lancement.index('executable="tf_odom"')
    assert "'pont'" in lancement[debut:debut + 400], (
        "tf_odom n'est admissible que dans le mode dégradé nommé, pas en même temps que l'EKF")


def test_l_ekf_de_simulation_publie_bien_odom():
    with open(os.path.join(RACINE, "clawbot_sim", "launch", "sim.launch.py"),
              encoding="utf-8") as f:
        lancement = f.read()
    debut = lancement.index('executable="ekf_node"')
    assert '("odometry/filtered", "odom")' in lancement[debut:debut + 600], (
        "robot_localization publie /odometry/filtered par défaut : /odom serait absent")


def test_le_pont_public_l_odometrie_brute():
    with open(os.path.join(RACINE, "clawbot_sim", "config", "pont.yaml"), encoding="utf-8") as f:
        pont = f.read()
    assert '"/odom_raw"' in pont, "le pont doit publier /odom_raw, l'entrée de l'EKF"
    assert 'ros_topic_name: "/odom"' not in pont, (
        "le pont ne doit pas publier /odom : cette sortie appartient à l'EKF")


# --- niveau graphe vivant, seulement s'il y en a un --------------------------------------
def _graphe_disponible() -> bool:
    try:
        sortie = subprocess.run(["ros2", "topic", "list"], capture_output=True, text=True,
                                timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(sortie.stdout.strip())


@pytest.mark.skipif(not _graphe_disponible(), reason="aucun graphe ROS vivant sur ce domaine")
def test_graphe_vivant_un_seul_editeur_par_sortie():
    for sujet in SORTIES:
        info = subprocess.run(["ros2", "topic", "info", sujet], capture_output=True, text=True,
                              timeout=8)
        if info.returncode != 0:
            continue
        ligne = next((l for l in info.stdout.splitlines() if "Publisher count" in l), "")
        assert ligne.strip().endswith("1"), f"{sujet} : {ligne.strip()!r}, un seul éditeur requis"
