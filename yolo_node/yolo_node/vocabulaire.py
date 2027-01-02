"""Vocabulaire du détecteur par description : étiquettes stables, phrases libres (P5-07).

Deux noms par objet, et ils ne jouent pas le même rôle :

  - l'**étiquette** (`balle_rouge`) est ce que le reste du robot lit dans `class_id` ;
  - la **phrase** (`red ball`) est ce que le modèle comprend. Elle est en anglais : son
    encodeur de texte a été entraîné sur des légendes anglaises.

Aucune dépendance ROS ni torch ici : la validation se teste seule. Une demande vient d'un
modèle de langage, donc elle est refusée en bloc si un seul élément est hors format — un
vocabulaire appliqué à moitié ferait croire qu'un objet est cherché alors qu'il ne l'est pas.
"""
from __future__ import annotations

import json
import re

MAX_OBJETS = 20
ETIQUETTE = re.compile(r"[a-z0-9_]{1,32}")
PHRASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ,'-]{0,63}")
IDENTIFIANT = re.compile(r"[A-Za-z0-9_-]{1,64}")


class VocabulaireInvalide(ValueError):
    """Demande hors format : rien n'est changé. `identifiant` : celui de la demande, si lisible."""

    identifiant = ""


def valider(objets) -> dict[str, str]:
    """Rend `{étiquette: phrase}` validé, ou lève sans rien appliquer."""
    if not isinstance(objets, dict) or not objets:
        raise VocabulaireInvalide("objets doit être un dictionnaire non vide {étiquette: phrase}")
    if len(objets) > MAX_OBJETS:
        raise VocabulaireInvalide(f"{len(objets)} objets demandés, {MAX_OBJETS} au plus")
    propres: dict[str, str] = {}
    for etiquette, phrase in objets.items():
        if not isinstance(etiquette, str) or not ETIQUETTE.fullmatch(etiquette):
            raise VocabulaireInvalide(f"étiquette refusée : {str(etiquette)[:40]!r}")
        if not isinstance(phrase, str) or not PHRASE.fullmatch(phrase.strip()):
            raise VocabulaireInvalide(f"phrase refusée pour {etiquette} : {str(phrase)[:70]!r}")
        phrase = " ".join(phrase.split()).lower()
        if phrase in propres.values():
            raise VocabulaireInvalide(f"phrase en double : {phrase!r}")
        propres[etiquette] = phrase
    return propres


def lire_demande(texte: str) -> tuple[str, dict[str, str]]:
    """Décode `{"id": ..., "objets": {...}}` ; l'identifiant revient dans l'accusé."""
    try:
        document = json.loads(texte)
    except (TypeError, ValueError) as erreur:
        raise VocabulaireInvalide(f"JSON illisible : {erreur}") from erreur
    if not isinstance(document, dict):
        raise VocabulaireInvalide("la demande doit être un objet JSON")
    identifiant = document.get("id", "")
    if not isinstance(identifiant, str) or not IDENTIFIANT.fullmatch(identifiant):
        raise VocabulaireInvalide("id absent ou hors format")
    try:
        return identifiant, valider(document.get("objets"))
    except VocabulaireInvalide as erreur:
        erreur.identifiant = identifiant        # le demandeur doit reconnaître son refus
        raise
