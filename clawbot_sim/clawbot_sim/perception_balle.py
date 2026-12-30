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
"""Détecte la balle rouge : couleur pour la trouver, profondeur pour la situer.

Deux flux, deux rôles. La couleur dit *où* dans l'image (une tache rouge sur un sol gris),
la profondeur dit *à quelle distance* au pixel correspondant. Sans la profondeur, une balle
de 8 cm à 1 m et une balle de 16 cm à 2 m se ressemblent.

La position est ensuite exprimée dans le repère `map` par TF, pour que Nav2 puisse la
recevoir comme un goal. Publier un cap ou une distance ne suffirait pas : un goal de
navigation est un point du monde.

Le résultat part sous deux formes : `vision_msgs/Detection2DArray` sur
`/perception/detections`, la forme que l'exécutif sait déjà lire, et un JSON sur
`/perception/balle` avec la position en mètres, la classe et la confiance.
"""
from __future__ import annotations

import json
import math

import numpy as np
import rclpy
from geometry_msgs.msg import PointStamped
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.duration import Duration
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String
from tf2_ros import Buffer, TransformListener

# Import nécessaire, jamais utilisé directement : c'est lui qui enregistre auprès de TF2 la
# conversion de `PointStamped`. Sans lui, `Buffer.transform()` lève « Type PointStamped is
# not loaded or supported » — message qui ne dit pas qu'il manque un import.
import tf2_geometry_msgs  # noqa: F401  isort:skip
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose

#: Seuils de couleur, en RGB normalisé. Une balle rouge franche a R très supérieur à V et B.
ROUGE_MIN = 90
ECART_MIN = 45
#: Nombre de pixels rouges en dessous duquel on ne dit rien : une tache isolée n'est pas un objet.
PIXELS_MIN = 40
#: Nom de classe publié, celui que la mission cherche.
CLASSE = "balle_rouge"


def masque_rouge(rgb: np.ndarray, rouge_min: int = ROUGE_MIN,
                 ecart_min: int = ECART_MIN) -> np.ndarray:
    """Masque booléen des pixels « franchement rouges » d'une image RGB (H, W, 3)."""
    r = rgb[:, :, 0].astype(np.int16)
    v = rgb[:, :, 1].astype(np.int16)
    b = rgb[:, :, 2].astype(np.int16)
    return (r >= rouge_min) & (r - v >= ecart_min) & (r - b >= ecart_min)


def centre_du_masque(masque: np.ndarray) -> tuple[int, int, int] | None:
    """Barycentre (u, v) du plus gros amas rouge, et sa surface en pixels.

    Le plus gros amas, pas la moyenne de tous : deux taches rouges dans l'image (une balle
    et un reflet) donneraient un point entre les deux, c'est-à-dire nulle part.
    """
    ys, xs = np.nonzero(masque)
    if len(xs) < PIXELS_MIN:
        return None
    return int(round(xs.mean())), int(round(ys.mean())), int(len(xs))


class PerceptionBalle(Node):
    """Publie la balle rouge vue, en pixels et en mètres."""

    def __init__(self) -> None:
        super().__init__("perception_balle")
        self.rgb = None
        self.profondeur = None
        self.info = None
        self.tampon = Buffer()
        self.ecouteur = TransformListener(self.tampon, self)
        self.detections = self.create_publisher(Detection2DArray, "/perception/detections", 10)
        self.position = self.create_publisher(String, "/perception/balle", 10)
        self.create_subscription(Image, "/camera/color/image_raw", self._sur_rgb,
                                 qos_profile_sensor_data)
        self.create_subscription(Image, "/camera/depth/image_raw", self._sur_profondeur,
                                 qos_profile_sensor_data)
        self.create_subscription(CameraInfo, "/camera/depth/camera_info", self._sur_info, 10)
        self.create_timer(0.2, self._traiter)

    def _sur_rgb(self, msg: Image) -> None:
        self.rgb = msg

    def _sur_profondeur(self, msg: Image) -> None:
        self.profondeur = msg

    def _sur_info(self, msg: CameraInfo) -> None:
        self.info = msg

    def _traiter(self) -> None:
        if self.rgb is None or self.profondeur is None or self.info is None:
            return
        image = np.frombuffer(bytes(self.rgb.data), dtype=np.uint8)
        attendu = self.rgb.height * self.rgb.width * 3
        if image.size < attendu:
            return
        rgb = image[:attendu].reshape(self.rgb.height, self.rgb.width, 3)
        trouve = centre_du_masque(masque_rouge(rgb))
        if trouve is None:
            return
        u, v, surface = trouve

        profondeur = np.frombuffer(bytes(self.profondeur.data), dtype=np.uint8)
        if profondeur.size < self.profondeur.height * self.profondeur.width * 4:
            return
        carte = profondeur.view(np.float32).reshape(self.profondeur.height, self.profondeur.width)
        z = float(carte[min(v, carte.shape[0] - 1), min(u, carte.shape[1] - 1)])
        if not math.isfinite(z) or z <= 0.0:
            return

        # Du pixel au point 3D. Le calcul donne des coordonnées dans le repère *optique*
        # (x à droite, y vers le bas, z dans l'axe) ; l'URDF ne définit pas ce repère pour
        # l'Astra, seulement `camera_link` (x avant, y à gauche, z en haut). On convertit,
        # sinon TF ne trouve pas le cadre et la position reste inutilisable.
        fx, cx, cy = self.info.k[0], self.info.k[2], self.info.k[5]
        opt_x = (u - cx) * z / fx
        opt_y = (v - cy) * z / fx
        point = PointStamped()
        point.header.stamp = self.rgb.header.stamp
        point.header.frame_id = "camera_link"
        point.point.x = z
        point.point.y = -opt_x
        point.point.z = -opt_y
        try:
            dans_map = self.tampon.transform(point, "map", timeout=Duration(seconds=0.2))
        except Exception as erreur:  # noqa: BLE001 — TF absent : on publie au moins la 2D
            # Le motif exact est journalisé une fois : sans lui, « position absente » ne dit
            # pas si c'est `map` qui manque, `camera_link`, ou l'horodatage.
            if not getattr(self, "_tf_signale", False):
                self.get_logger().warning(f"TF map <- camera_link indisponible : {erreur}")
                self._tf_signale = True
            dans_map = None

        detection = Detection2DArray()
        detection.header = self.rgb.header
        objet = Detection2D()
        objet.bbox.center.position.x = float(u)
        objet.bbox.center.position.y = float(v)
        objet.bbox.size_x = math.sqrt(surface)
        objet.bbox.size_y = math.sqrt(surface)
        hypothese = ObjectHypothesisWithPose()
        hypothese.hypothesis.class_id = CLASSE
        hypothese.hypothesis.score = min(1.0, surface / 2000.0)
        objet.results.append(hypothese)
        detection.detections.append(objet)
        self.detections.publish(detection)

        charge = {"classe": CLASSE, "pixels": surface, "u": u, "v": v,
                  "distance_m": round(z, 3)}
        if dans_map is not None:
            charge["map"] = {"x": round(dans_map.point.x, 3),
                             "y": round(dans_map.point.y, 3),
                             "z": round(dans_map.point.z, 3)}
        self.position.publish(String(data=json.dumps(charge)))


def main() -> None:
    """Point d'entrée du nœud."""
    rclpy.init()
    noeud = PerceptionBalle()
    try:
        rclpy.spin(noeud)
    except KeyboardInterrupt:
        pass
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
