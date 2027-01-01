"""Cohérence des unités systemd — le défaut qui a produit `not-found` et le double éditeur.

Trois règles, lues sur les fichiers `services/*.service` du dépôt, sans systemd ni robot :

1. **Aucune dépendance orpheline.** Tout `Requires=` ou `After=` qui désigne un `.service` doit
   exister dans `services/`. Un `Requires=` vers une unité supprimée passe sinon inaperçu
   jusqu'au jour où systemd refuse de démarrer le service (cas de `clawbot-director`).
2. **Aucune exclusion mutuelle.** Deux unités ne peuvent pas s'exiger et s'exclure à la fois,
   ni se déclarer mutuellement `Conflicts=`.
3. **Un seul déclarant par topic exclusif.** `/cmd_vel_safe`, `/safety/state` et
   `/safety/reflex_permit` ne peuvent avoir qu'un éditeur : c'est un état de sûreté, pas une
   préférence. Le cas réel : `arbitrator.py:110` et `reflex_translation_node.cpp:110`
   publiaient tous deux `/cmd_vel_safe`.
"""
from pathlib import Path
import re

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "services"
SYSTEMD = RACINE / "systemd"

# Unités du système, hors périmètre : ce ne sont pas les nôtres.
UNITES_SYSTEME = {
    "network.target", "network-online.target", "multi-user.target", "bluetooth.target",
    "graphical.target", "basic.target", "sysinit.target", "shutdown.target",
    "local-fs.target", "sockets.target", "timers.target", "default.target", "getty.target",
    # Unités fournies par le système d'exploitation, pas par ce dépôt.
    "docker.service", "ssh.service", "systemd-journald.service", "dbus.service",
}

# Topics dont un seul service peut être l'éditeur, avec l'unité qui le détient légitimement.
# Décision C04 : l'autorité de vitesse est au réflexe ; P2-01 : l'état et le permis au nœud
# d'état. L'ancien arbitre ne doit plus rien éditer de tel.
AUTORITES_EXCLUSIVES = {
    "/cmd_vel_safe": "clawbot-reflexes.service",
    "/safety/state": "clawbot-safety-state.service",
    "/safety/reflex_permit": "clawbot-safety-state.service",
}

# Déclarations lues dans le dépôt : service -> topics qu'il édite. Ne figurent ici que les
# unités que le déploiement installe réellement (`services/INSTALLES.txt`).
EDITEURS_DECLARES = {
    "clawbot-reflexes.service": ["/cmd_vel_safe"],
    "clawbot-safety-state.service": ["/safety/state", "/safety/reflex_permit"],
}


def installees():
    """Unités que le déploiement pose dans /etc, d'après le manifeste."""
    manifeste = SERVICES / "INSTALLES.txt"
    assert manifeste.exists(), "manifeste services/INSTALLES.txt absent"
    return {l.strip() for l in manifeste.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")}


def unites():
    return sorted(list(SERVICES.glob("*.service")) + list(SYSTEMD.glob("*.service")))


def directives(chemin, nom):
    """Valeurs d'une directive, en gérant les répétitions et les listes séparées par espaces."""
    valeurs = []
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if ligne.startswith("#") or "=" not in ligne:
            continue
        cle, _, valeur = ligne.partition("=")
        if cle.strip() == nom:
            valeurs.extend(valeur.split())
    return valeurs


def dependances(chemin):
    return set(directives(chemin, "Requires")) | set(directives(chemin, "After"))


def test_aucune_dependance_orpheline():
    """Tout `Requires=` ou `After=` doit désigner une unité du dépôt."""
    connues = {p.name for p in unites()} | UNITES_SYSTEME
    orphelines = []
    for chemin in unites():
        for cible in dependances(chemin):
            if cible not in connues:
                orphelines.append(f"{chemin.name} -> {cible}")
    assert not orphelines, "dépendances vers des unités absentes du dépôt : " + \
        ", ".join(sorted(orphelines))


def test_toute_unite_installee_existe_dans_le_depot():
    connues = {p.name for p in unites()}
    manquantes = sorted(installees() - connues)
    assert not manquantes, "unités installées mais absentes du dépôt : " + ", ".join(manquantes)


def test_aucune_exclusion_mutuelle():
    """Deux unités ne peuvent pas s'exiger et s'exclure en même temps."""
    conflits = {p.name: set(directives(p, "Conflicts")) for p in unites()}
    exigences = {p.name: set(directives(p, "Requires")) for p in unites()}
    fautes = []
    for a, cibles in exigences.items():
        for b in cibles:
            if b in conflits.get(a, set()):
                fautes.append(f"{a} exige et exclut {b}")
            if a in conflits.get(b, set()):
                fautes.append(f"{a} exige {b}, qui l'exclut")
    assert not fautes, "exclusions mutuelles : " + ", ".join(sorted(fautes))


def test_un_seul_editeur_par_topic_exclusif():
    """Un topic exclusif ne peut avoir qu'un déclarant, et c'est celui que la décision nomme."""
    for topic, unité_attendue in AUTORITES_EXCLUSIVES.items():
        editeurs = [u for u, topics in EDITEURS_DECLARES.items()
                    if topic in topics and u in installees()]
        assert editeurs, f"aucun éditeur déclaré pour {topic}"
        assert editeurs == [unité_attendue], (
            f"{topic} a {len(editeurs)} éditeurs déclarés ({', '.join(editeurs)}) ; "
            f"l'autorité doit être {unité_attendue} seule")


def test_l_arbitre_n_est_plus_installe():
    assert "clawbot-safety-arbitrator.service" not in installees(), (
        "l'ancien arbitre est encore installé : il cumulerait l'état et le permis avec le "
        "nouveau nœud")


def test_l_arbitre_n_est_plus_installe_ni_exige():
    """L'ancien arbitre ne doit plus être exigé par personne : il cumulait les deux rôles."""
    for chemin in unites():
        assert "clawbot-safety-arbitrator.service" not in directives(chemin, "Requires"), (
            f"{chemin.name} exige encore l'ancien arbitre")


def test_director_et_arm_guard_exigent_le_noeud_d_etat():
    for nom in ("clawbot-director.service", "clawbot-arm-guard.service"):
        chemin = SERVICES / nom
        assert chemin.exists(), f"{nom} absent du dépôt"
        assert "clawbot-safety-state.service" in directives(chemin, "Requires"), (
            f"{nom} doit exiger le nœud d'état")
