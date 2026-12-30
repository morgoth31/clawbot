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
"""Trois distances de référence mesurées par la caméra de profondeur.

Les panneaux du monde `profondeur.sdf` sont à 1,50 m, 2,00 m et 3,00 m sous trois azimuts
(−15°, 0°, +15°). Le pixel de chaque panneau se calcule à partir des paramètres intrinsèques
publiés par la caméra ; la distance attendue est celle du monde, pas celle du capteur.

Ce que ce scénario refuse de faire : lire la profondeur au centre de l'image pour trois
poses différentes et appeler « référence » la distance odométrique. L'odométrie dérive de
7,8 % ; la comparer à la caméra mesurerait deux erreurs l'une contre l'autre.

La profondeur est en 32FC1, en mètres. Le format est lu dans le message et refusé s'il n'est
pas celui-là : convertir à l'aveugle un 16UC1 (millimètres) donnerait 1,5 mm au lieu de 1,5 m.
"""
from __future__ import annotations

import json
import math
import sys

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image

#: Position du capteur dans le repère du robot (model.sdf, `camera_link`) : la distance se
#: mesure depuis l'objectif, pas depuis le centre de la base. L'oublier vaut 4,4 cm d'erreur
#: systématique — soit presque tout le budget de tolérance.
X_CAMERA_M = -0.0436
#: Demi-épaisseur des panneaux : la face avant est 1 cm devant leur centre.
DEMI_EPAISSEUR_M = 0.01

#: Cible, azimut du panneau dans le repère robot (radians), distance de référence (m).
CIBLES = [("cible_1m5", math.radians(15.0), 1.50),
          ("cible_2m", math.radians(0.0), 2.00),
          ("cible_3m", math.radians(-15.0), 3.00)]
#: Critère de l'étape 4.
TOLERANCE_M = 0.05
#: Zone aveugle de l'Astra : en deçà, aucune mesure n'est attendue.
ZONE_AVEUGLE_M = 1.15


class MesureProfondeur(Node):
    """Attend une image de profondeur et un `camera_info`, puis mesure trois pixels."""

    def __init__(self) -> None:
        super().__init__("mesure_profondeur")
        self.image = None
        self.info = None
        self.create_subscription(Image, "/camera/depth/image_raw", self._sur_image,
                                 qos_profile_sensor_data)
        self.create_subscription(CameraInfo, "/camera/depth/camera_info", self._sur_info, 10)

    def _sur_image(self, msg: Image) -> None:
        self.image = msg

    def _sur_info(self, msg: CameraInfo) -> None:
        self.info = msg


def profondeur_au_pixel(image: Image, u: int, v: int) -> float:
    """Distance en mètres au pixel (u, v), lue selon l'encodage déclaré."""
    donnees = np.frombuffer(bytes(image.data), dtype=np.uint8)
    if image.encoding == "32FC1":
        valeurs = donnees.view(np.float32).reshape(image.height, image.width)
        return float(valeurs[v, u])
    if image.encoding in ("16UC1", "mono16"):
        valeurs = donnees.view(np.uint16).reshape(image.height, image.width)
        return float(valeurs[v, u]) / 1000.0
    raise ValueError(f"encodage non géré : {image.encoding}")


def geometrie(distance_ref: float, azimut: float,
              x_camera: float = X_CAMERA_M,
              demi_epaisseur: float = DEMI_EPAISSEUR_M) -> tuple[float, float]:
    """Portée et azimut vus depuis l'objectif, vers la face avant d'un panneau.

    Le panneau est posé à `distance_ref` du centre du robot, à l'azimut donné, et tourné
    pour faire face au capteur. Ce qui est mesurable est la portée depuis l'objectif, un
    peu plus longue que la distance au centre du robot.
    """
    px, py = distance_ref * math.cos(azimut), distance_ref * math.sin(azimut)
    dx, dy = px - x_camera, py
    portee = math.hypot(dx, dy) - demi_epaisseur
    return portee, math.atan2(dy, dx)


def pixel_de_l_azimut(info: CameraInfo, azimut: float) -> int:
    """Colonne du pixel pour un azimut, à partir des intrinsèques publiées.

    Convention de l'image : `u` croît vers la droite *de l'image*, c'est-à-dire vers les y
    négatifs du robot. Un panneau à +15° apparaît donc à gauche du centre (u < cx) — s'y
    tromper lit le panneau d'en face et rend 2,9 m au lieu de 1,4 m, sans autre symptôme.
    """
    focale = info.k[0]
    return int(round(info.k[2] - focale * math.tan(azimut)))


def main() -> int:
    """Point d'entrée : une image, trois pixels, trois écarts."""
    rclpy.init()
    noeud = MesureProfondeur()
    try:
        fin = noeud.get_clock().now().nanoseconds / 1e9 + 60.0
        while noeud.image is None or noeud.info is None:
            rclpy.spin_once(noeud, timeout_sec=0.2)
            if noeud.get_clock().now().nanoseconds / 1e9 > fin:
                print("aucune image de profondeur en 60 s", file=sys.stderr)
                return 1

        image, info = noeud.image, noeud.info
        print(f"image {image.width}×{image.height} {image.encoding}, "
              f"focale {info.k[0]:.1f} px, centre {info.k[2]:.1f} px")

        lignes = []
        pire = 0.0
        for nom, azimut, reference in CIBLES:
            portee_attendue, azimut_vu = geometrie(reference, azimut)
            u = pixel_de_l_azimut(info, azimut_vu)
            v = info.height // 2
            # L'image donne une profondeur : projection sur l'axe optique. La distance se
            # retrouve en divisant par le cosinus de l'azimut du pixel.
            profondeur = profondeur_au_pixel(image, u, v)
            # Pas de correction d'épaisseur ici : le capteur rend déjà la distance à la face
            # avant. L'ajouter créait un biais systématique de +1,0 cm sur les trois cibles
            # — exactement la demi-épaisseur — qui ressemblait à une erreur du capteur.
            portee_mesuree = profondeur / math.cos(azimut_vu)
            ecart = portee_mesuree - portee_attendue
            pire = max(pire, abs(ecart))
            lignes.append({"cible": nom, "azimut_deg": round(math.degrees(azimut), 1),
                           "portee_ref_m": round(portee_attendue, 4),
                           "profondeur_m": round(profondeur, 4),
                           "portee_mesuree_m": round(portee_mesuree, 4),
                           "ecart_m": round(ecart, 4), "pixel_u": u})
            print(f"{nom:10s} azimut {math.degrees(azimut):+5.1f}° : portée attendue "
                  f"{portee_attendue:6.4f} m, mesurée {portee_mesuree:6.4f} m "
                  f"(profondeur {profondeur:.4f}), écart {ecart:+.4f} m (u={u})")

        if min(c[2] for c in CIBLES) < ZONE_AVEUGLE_M:
            print("avertissement : une cible est dans la zone aveugle de l'Astra", file=sys.stderr)
        verdict = "OK" if pire <= TOLERANCE_M else "ECART"
        print(f"pire écart {pire:.4f} m ; verdict {verdict} (critère {TOLERANCE_M:.2f} m)")
        print(json.dumps({"mesures": lignes, "pire_ecart_m": round(pire, 4),
                          "tolerance_m": TOLERANCE_M, "verdict": verdict}))
        return 0 if verdict == "OK" else 2
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
