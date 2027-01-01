#!/usr/bin/env python3
# Copyright 2026 Clawbot
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Démo : des tâches demandées à l'agent, exécutées par le robot dans Gazebo.

Le chemin est celui de la production, et il est respecté dans l'ordre :

    client MCP  ->  serveur MCP (`clawbot_mcp`)  ->  exécutif  ->  serveur de skills
                ->  réflexes S1  ->  /cmd_vel_safe  ->  Gazebo

Ce script est le **client**. Il ne publie aucune vitesse et n'appelle aucun service de
sûreté pour bouger : il parle MCP, comme le ferait Hermes. L'armement, lui, est un geste
opérateur et se fait à part (`--armer`), avec le jeton lu dans un fichier.

L'effet de chaque tâche est mesuré sur `/odom` — pas sur la réponse du skill, qui est une
affirmation du code mesuré.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import threading
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from std_srvs.srv import Trigger

#: Tâches de la démonstration : un déplacement, une rotation, un retour, une pause.
TACHES_DEFAUT = [
    ("move_relative", {"dx_m": 0.30}),
    ("rotate", {"angle_rad": 1.5708}),
    ("move_relative", {"dx_m": 0.20}),
    ("wait", {"seconds": 1.0}),
]


class Mesure(Node):
    """Lit `/odom` et arme S1 — rien d'autre.

    Le nœud tourne dans un fil séparé : le client MCP est asynchrone, et mélanger les deux
    boucles dans un même fil donne des mesures prises pendant que la réponse MCP est en
    attente, c'est-à-dire à un instant que personne ne contrôle.
    """

    def __init__(self) -> None:
        super().__init__("demo_client")
        self.x = self.y = self.lacet = 0.0
        self.recus = 0
        self.observation = None
        self.etat_s1 = ""
        self.create_subscription(Odometry, "/odom", self._sur_odom, qos_profile_sensor_data)
        from std_msgs.msg import String  # import local : le module n'en a besoin qu'ici
        self.create_subscription(String, "/safety/state", self._sur_etat, 10)

    def _sur_odom(self, msg: Odometry) -> None:
        self.x = msg.pose.pose.position.x
        self.y = msg.pose.pose.position.y
        q = msg.pose.pose.orientation
        self.lacet = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                                1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.recus += 1
        self.observation = (self.x, self.y, self.lacet, time.monotonic())

    def _sur_etat(self, msg) -> None:
        self.etat_s1 = msg.data

    def attendre(self, condition, limite_s: float) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            if condition():
                return True
            time.sleep(0.05)
        return False

    def armer(self, limite_s: float = 120.0) -> tuple[bool, str]:
        """PBIT puis armement autonome : deux services, et l'état publié doit suivre."""
        if not self.attendre(lambda: self.recus > 5, limite_s):
            return False, "aucune odométrie"
        for nom in ("/safety/complete_pbit", "/safety/arm_autonomous"):
            client = self.create_client(Trigger, nom)
            if not client.wait_for_service(timeout_sec=30.0):
                return False, f"service {nom} absent"
            futur = client.call_async(Trigger.Request())
            fin = time.monotonic() + 30.0
            while not futur.done() and time.monotonic() < fin:
                time.sleep(0.05)
            if not futur.done() or not futur.result().success:
                motif = futur.result().message if futur.done() else "délai dépassé"
                return False, f"{nom} : {motif}"
        # L'état arrive à 20 Hz : sans cette attente, le premier skill part avec l'état
        # précédent et se refuse lui-même (SAFETY_NOT_ARMED).
        if not self.attendre(lambda: "ARMED_AUTONOMOUS" in self.etat_s1, 5.0):
            return False, f"S1 n'annonce pas ARMED_AUTONOMOUS (état : {self.etat_s1[:80]})"
        return True, "armé"


def _charger_client_mcp():
    """Rend (client_session, transport) selon la version du SDK installée.

    Le SDK a renommé deux fois : `streamablehttp_client` puis `streamable_http_client`.
    Importer l'un en dur fait échouer la démo sur une image à jour pour une raison qui n'a
    rien à voir avec le robot.
    """
    from mcp import ClientSession
    from mcp.client import streamable_http as sh
    transport = getattr(sh, "streamable_http_client", None) or getattr(
        sh, "streamablehttp_client", None)
    if transport is None:
        raise RuntimeError("SDK mcp : aucune fonction de transport HTTP streamable trouvée")
    return ClientSession, transport


async def jouer(url: str, jeton: str, taches: list, mesure: Mesure) -> int:
    """Joue les tâches par MCP et mesure l'effet de chacune sur `/odom`."""
    ClientSession, transport = _charger_client_mcp()
    entetes = {"Authorization": f"Bearer {jeton}"} if jeton else {}
    echecs = 0
    # L'en-tête d'authentification passe par le client HTTP, pas par le transport : la
    # signature du SDK est `streamable_http_client(url, *, http_client=…)` et lui donner
    # `headers=` lève « unexpected keyword argument: headers ». Et le SDK embarque son
    # propre httpx (`httpx2`), qui n'est pas celui du système.
    try:
        import httpx2 as httpx
    except ImportError:  # SDK plus ancien : httpx standard
        import httpx
    async with httpx.AsyncClient(headers=entetes) as http_client, \
            transport(url, http_client=http_client) as flux:
        lecture, ecriture = flux[0], flux[1]
        async with ClientSession(lecture, ecriture) as session:
            await session.initialize()
            outils = await session.list_tools()
            print("outils MCP :", ", ".join(t.name for t in outils.tools[:12]), flush=True)
            etat = await session.call_tool("get_robot_status", {})
            print("état :", etat.content[0].text[:200] if etat.content else "—", flush=True)

            from clawbot_sim.verdict_demo import effet_confirme

            async def outil(nom, arguments):
                resultat = await session.call_tool(nom, arguments)
                charge = json.loads(resultat.content[0].text) if resultat.content else {}
                return charge if isinstance(charge, dict) else {}

            for index, (skill, params) in enumerate(taches, start=1):
                if skill not in ("move_relative", "rotate", "wait"):
                    print(f"{skill}: pas de mesure d'effet dans ce banc", flush=True)
                    return echecs + 1
                avant = mesure.observation
                if avant is None or time.monotonic() - avant[3] > 0.5:
                    print("odométrie absente ou périmée", flush=True)
                    return echecs + 1
                t0 = time.monotonic()
                charge = await outil("start_skill", {"skill": skill, "params": params,
                                                     "timeout_s": 60.0})
                mission = charge.get("mission_id")
                etat = "UNKNOWN"
                if charge.get("ok") is True and isinstance(mission, str) and mission:
                    fin = time.monotonic() + 75.0
                    while time.monotonic() < fin:
                        suivi = await outil("get_mission_status", {"mission_id": mission})
                        etat = suivi.get("state", "UNKNOWN") if suivi.get("ok") is True else "UNKNOWN"
                        if etat in ("SUCCEEDED", "FAILED", "ABORTED", "CANCELED", "WAITING_DECISION"):
                            break
                        await asyncio.sleep(.2)
                if etat != "SUCCEEDED":
                    # Ce banc SIM ne lance pas un autre goal sur un résultat incertain.
                    await outil("stop_robot", {})
                    print(f"{index}. {skill}: résultat terminal non réussi ({etat})", flush=True)
                    return echecs + 1
                # Attendre une nouvelle mesure après le statut terminal.
                borne = time.monotonic()
                for _ in range(20):
                    await asyncio.sleep(.05)
                    if mesure.observation is not None and mesure.observation[3] > borne:
                        break
                apres = mesure.observation
                juste = (apres is not None and apres[3] > borne and
                         time.monotonic() - apres[3] < .5 and
                         effet_confirme(skill, params, avant[:3], apres[:3]))
                print(f"{index}. {skill}: {etat}, effet={'OK' if juste else 'ECART'} "
                      f"en {time.monotonic()-t0:.1f} s ; avant={avant[:3]} ; "
                      f"après={apres[:3] if apres else None}", flush=True)
                if not juste:
                    await outil("stop_robot", {})
                    return echecs + 1
    return echecs


def main() -> int:
    """Point d'entrée : armer si demandé, puis jouer les tâches par MCP."""
    parseur = argparse.ArgumentParser(description="Démo Clawbot : l'agent demande, Gazebo exécute")
    parseur.add_argument("--url", default="http://127.0.0.1:8765/mcp",
                         help="URL du serveur MCP (streamable HTTP)")
    parseur.add_argument("--jeton-env", default="CLAWBOT_MCP_TOKEN",
                         help="variable d'environnement portant le jeton MCP")
    parseur.add_argument("--armer", action="store_true",
                         help="faire le PBIT et armer S1 (geste opérateur)")
    parseur.add_argument("--taches", default="",
                         help='JSON des tâches, ou vide pour la séquence par défaut')
    arguments = parseur.parse_args()

    import os
    jeton = os.environ.get(arguments.jeton_env, "")
    if not jeton:
        print(f"jeton MCP absent ({arguments.jeton_env})", file=sys.stderr)
        return 2
    taches = json.loads(arguments.taches) if arguments.taches.strip() else TACHES_DEFAUT

    rclpy.init()
    mesure = Mesure()
    fil = threading.Thread(target=rclpy.spin, args=(mesure,), daemon=True)
    fil.start()
    try:
        if arguments.armer:
            ok, message = mesure.armer()
            print(f"armement : {'OK' if ok else 'ÉCHEC'} — {message}", flush=True)
            if not ok:
                return 1
        echecs = asyncio.run(jouer(arguments.url, jeton, taches, mesure))
        print("Banc MCP : " + ("OK" if echecs == 0 else "ECHEC (séquence interrompue)"))
        return 0 if echecs == 0 else 2
    finally:
        # Ordre imposé : arrêter le contexte d'abord, joindre le fil, détruire ensuite.
        # Détruire un nœud pendant que son fil de spin tourne donne « terminate called
        # without an active exception » — le script meurt après avoir mesuré, et la phase
        # suivante de la démo ne part jamais.
        if rclpy.ok():
            rclpy.shutdown()
        fil.join(timeout=2.0)
        mesure.destroy_node()


if __name__ == "__main__":
    sys.exit(main())
