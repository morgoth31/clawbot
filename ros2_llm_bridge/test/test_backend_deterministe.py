"""
Tests déterministes du client HTTP du pont, sans aucun service réel.

Le client du pont est un `httpx.AsyncClient`. On lui substitue un
`httpx.MockTransport` : le code exercé est celui de production (`_hw_get`,
`_hw_post`), le transport seul est simulé. Aucune connexion ne sort de la machine,
donc ces cas sont exécutables dans le profil déterministe de la CI.

Couverture : réponse nominale, erreur HTTP, délai dépassé, corps non-JSON, et
vérification que le corps envoyé en POST est bien celui attendu.

Les tests du service réellement en écoute restent dans `test_backend_services.py`,
marqués `integration` : ils exigent les ports 8000/8001 et ne font pas partie du
profil déterministe.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from ros2_llm_bridge.bridge_node import BridgeNode


def _noeud_avec(handler):
    """Construit un BridgeNode sans initialisation ROS : seul le client HTTP nous intéresse."""
    noeud = object.__new__(BridgeNode)
    noeud._hw = httpx.AsyncClient(
        base_url="http://hardware.test", transport=httpx.MockTransport(handler)
    )
    return noeud


def _executer(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


def test_get_nominal_rend_le_json():
    vu = {}

    def handler(request):
        vu["url"] = str(request.url)
        return httpx.Response(200, json={"status": "ok", "ros2": True})

    noeud = _noeud_avec(handler)
    assert _executer(noeud._hw_get("/health")) == {"status": "ok", "ros2": True}
    assert vu["url"].startswith("http://hardware.test/health")


def test_post_transmet_le_corps():
    recu = {}

    def handler(request):
        recu["corps"] = json.loads(request.content)
        return httpx.Response(200, json={"status": "ok", "g": recu["corps"]["g"]})

    noeud = _noeud_avec(handler)
    rendu = _executer(noeud._hw_post("/lamps", {"r": 0, "g": 255, "b": 0}))
    assert recu["corps"] == {"r": 0, "g": 255, "b": 0}
    assert rendu["g"] == 255


def test_erreur_http_est_propagee():
    noeud = _noeud_avec(lambda request: httpx.Response(503, text="indisponible"))
    with pytest.raises(httpx.HTTPStatusError):
        _executer(noeud._hw_get("/health"))


def test_delai_depasse_est_propage():
    def handler(request):
        raise httpx.ReadTimeout("délai dépassé", request=request)

    noeud = _noeud_avec(handler)
    with pytest.raises(httpx.ReadTimeout):
        _executer(noeud._hw_get("/health"))


def test_corps_non_json_leve_une_erreur_explicite():
    noeud = _noeud_avec(lambda request: httpx.Response(200, text="<html>pas du json</html>"))
    with pytest.raises(json.JSONDecodeError):
        _executer(noeud._hw_get("/health"))


def test_aucune_connexion_reseau_reelle():
    """Garde-fou : le client de ces tests ne peut joindre que le transport simulé."""
    noeud = _noeud_avec(lambda request: httpx.Response(200, json={}))
    assert isinstance(noeud._hw._transport, httpx.MockTransport)
    assert noeud._hw.base_url.host == "hardware.test"
