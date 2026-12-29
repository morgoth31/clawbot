"""Registre des skills : schéma, capacités, bornes, délai (REQ-EXEC-001).

Le schéma et les bornes vivent au même endroit (référentiel §7) : un skill qui
n'aurait pas de borne chiffrée ne peut pas être exécuté en sécurité.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ErreurRegistre(ValueError):
    pass


@dataclass
class Definition:
    nom: str
    description: str = ""
    params_schema: dict = field(default_factory=dict)
    requires: list[str] = field(default_factory=list)
    # Dépendances qui varient selon un paramètre (ex. `camera`) : {param: {valeur: [capacités]}}
    requires_by_param: dict = field(default_factory=dict)
    timeout_s: float = 30.0
    bornes: dict = field(default_factory=dict)


def charger(chemin: str | Path) -> dict[str, Definition]:
    document = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or {}
    brut = document.get("skills")
    if not isinstance(brut, dict) or not brut:
        raise ErreurRegistre(f"{chemin} : clé « skills » absente ou vide")
    definitions: dict[str, Definition] = {}
    for nom, donnees in brut.items():
        donnees = donnees or {}
        schema = donnees.get("params_schema")
        if not isinstance(schema, dict):
            raise ErreurRegistre(f"{nom} : params_schema absent")
        if schema.get("type") != "object":
            raise ErreurRegistre(f"{nom} : le schéma doit décrire un objet")
        definitions[nom] = Definition(
            nom=nom,
            description=str(donnees.get("description", "")),
            params_schema=schema,
            requires=list(donnees.get("requires") or []),
            requires_by_param=dict(donnees.get("requires_by_param") or {}),
            timeout_s=float(donnees.get("timeout_s", 30.0)),
            bornes=dict(donnees.get("bornes") or {}),
        )
    return definitions


def valider_parametres(definition: Definition, params: dict) -> list[str]:
    """Liste des écarts au schéma ; vide si les paramètres sont acceptables.

    `jsonschema` n'est plus une dépendance obligatoire : sur un poste qui ne l'a pas
    (image de simulation minimale), l'ancien import levait une exception *hors* du
    try/except du serveur, le goal était abandonné avec un résultat par défaut — et
    un lecteur pressé y voyait `outcome: 0`, c'est-à-dire un succès. Un contrôle de
    précondition ne doit jamais dépendre d'un paquet optionnel. On valide donc le
    sous-ensemble utilisé par le registre (objet, required, types, bornes,
    additionalProperties) avec du code local, et on garde jsonschema quand il est là.
    """
    try:
        import jsonschema                     # noqa: PLC0415 - dépendance optionnelle
        # Toutes les versions installées ne connaissent pas Draft 2020-12 (une 3.x
        # d'un dépôt système suffit à faire échouer l'attribut) : si la classe manque,
        # on retombe sur le validateur local plutôt que de refuser la mission.
        constructeur = jsonschema.Draft202012Validator
    except (ImportError, AttributeError):
        return _valider_local(definition.params_schema, params)

    validateur = constructeur(definition.params_schema)
    erreurs = []
    for erreur in sorted(validateur.iter_errors(params), key=lambda e: list(e.path)):
        chemin = "/".join(str(p) for p in erreur.path) or "<racine>"
        erreurs.append(f"{chemin}: {erreur.message}")
    return erreurs


def _valider_local(schema: dict, valeurs: dict) -> list[str]:
    """Validateur minimal, sans dépendance, du sous-ensemble JSON Schema utilisé."""
    erreurs: list[str] = []

    def type_ok(valeur, attendu):
        correspond = {
            "object": dict, "array": list, "string": str, "boolean": bool,
            "integer": int, "number": (int, float), "null": type(None),
        }.get(attendu)
        if correspond is None:
            return True                        # type inconnu : on ne bloque pas
        if attendu in ("integer", "number") and isinstance(valeur, bool):
            return False                       # un booléen n'est pas un nombre
        return isinstance(valeur, correspond)

    proprietes = schema.get("properties") or {}
    for nom in schema.get("required") or []:
        if nom not in valeurs:
            erreurs.append(f"{nom}: champ requis absent")

    if schema.get("additionalProperties") is False:
        for nom in valeurs:
            if nom not in proprietes:
                erreurs.append(f"{nom}: champ non autorisé")

    for nom, valeur in valeurs.items():
        regle = proprietes.get(nom)
        if not isinstance(regle, dict):
            continue
        attendu = regle.get("type")
        if attendu and not type_ok(valeur, attendu):
            erreurs.append(f"{nom}: type {attendu} attendu")
            continue
        if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
            minimum = regle.get("minimum")
            maximum = regle.get("maximum")
            excl_min = regle.get("exclusiveMinimum")
            if minimum is not None and valeur < minimum:
                erreurs.append(f"{nom}: {valeur} < minimum {minimum}")
            if maximum is not None and valeur > maximum:
                erreurs.append(f"{nom}: {valeur} > maximum {maximum}")
            if excl_min is not None and valeur <= excl_min:
                erreurs.append(f"{nom}: {valeur} <= {excl_min} exclu")
        enum = regle.get("enum")
        if enum is not None and valeur not in enum:
            erreurs.append(f"{nom}: valeur hors énumération")
    return erreurs
