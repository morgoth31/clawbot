"""Nœud `localisateur_3d` : détections 2D + profondeur recalée -> positions 3D.

Entrées : `detections` (Detection2DArray), `profondeur` (Image), `camera_info` (CameraInfo).
Les trois doivent partager le **même repère optique** : boîte et profondeur sont comparées
pixel à pixel. Si les repères diffèrent, le nœud refuse et dit pourquoi.

Sortie : `/perception/objets_3d` (vision_msgs/Detection3DArray) dans `repere_fixe`, et
`/perception/objets_3d/refus` (String JSON) avec le motif de chaque rejet.
"""
from __future__ import annotations

import json
from collections import deque

import rclpy
import tf2_geometry_msgs  # noqa: F401 — enregistre la conversion PointStamped auprès de TF2
from geometry_msgs.msg import PointStamped
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener
from vision_msgs.msg import (Detection2DArray, Detection3D, Detection3DArray,
                             ObjectHypothesisWithPose)

from .projection import Filtre, Intrinseques, mesurer, profondeur_en_metres


def secondes(stamp) -> float:
    return stamp.sec + stamp.nanosec * 1e-9


class Localisateur(Node):
    def __init__(self, **kw) -> None:
        super().__init__("localisateur_3d", **kw)
        p = self.declare_parameter
        self.repere = p("repere_fixe", "map").value
        self.z_min = float(p("z_min", 0.6).value)
        self.z_max = float(p("z_max", 3.5).value)
        self.ecart_max_s = float(p("ecart_max_s", 0.06).value)
        self.score_min = float(p("score_min", 0.5).value)
        self.rayon_max = float(p("rayon_max_m", 0.05).value)
        self.filtre = Filtre(int(p("mesures_concordantes", 5).value),
                             float(p("dispersion_max_m", 0.02).value),
                             float(p("age_max_s", 1.5).value))
        self.images: deque = deque(maxlen=45)   # 1,5 s à 30 Hz : le temps d'une inférence
        self.info: CameraInfo | None = None
        self.tampon = Buffer()
        self.ecoute = TransformListener(self.tampon, self)
        # « Au mieux », la moitié des images de 1,2 Mo se perdent sous charge, et chaque perte
        # devient un PROFONDEUR_DESYNCHRONISEE. En « fiable », 16 sur 16 reçues (simulation,
        # 2027-01-02). Jamais par défaut : face à un pilote qui publie « au mieux », un
        # abonné fiable ne reçoit rien du tout.
        fiable = bool(p("profondeur_fiable", False).value)
        self.create_subscription(Image, "profondeur", self.images.append,
                                 QoSProfile(depth=10) if fiable else qos_profile_sensor_data)
        self.create_subscription(CameraInfo, "camera_info", self._sur_info,
                                 qos_profile_sensor_data)
        self.create_subscription(Detection2DArray, "detections", self._sur_detections, 10)
        self.pub = self.create_publisher(Detection3DArray, "/perception/objets_3d", 10)
        self.pub_refus = self.create_publisher(String, "/perception/objets_3d/refus", 10)

    def _sur_info(self, msg: CameraInfo) -> None:
        self.info = msg

    def _refuser(self, motif: str, classe: str = "", **detail) -> None:
        self.pub_refus.publish(String(data=json.dumps(
            {"motif": motif, "classe": classe, **detail}, ensure_ascii=False)))

    def _sur_detections(self, msg: Detection2DArray) -> None:
        if not msg.detections:
            return
        if self.info is None or self.info.k[0] <= 0.0:
            return self._refuser("INTRINSEQUES_ABSENTES")
        if not self.images:
            return self._refuser("PROFONDEUR_ABSENTE")
        t = secondes(msg.header.stamp)
        image = min(self.images, key=lambda i: abs(secondes(i.header.stamp) - t))
        ecart = abs(secondes(image.header.stamp) - t)
        if ecart > self.ecart_max_s:
            return self._refuser("PROFONDEUR_DESYNCHRONISEE", ecart_s=round(ecart, 3))
        if image.header.frame_id != msg.header.frame_id:
            return self._refuser("REPERES_DIFFERENTS", profondeur=image.header.frame_id,
                                 couleur=msg.header.frame_id)
        if (self.info.width, self.info.height) != (image.width, image.height):
            return self._refuser("TAILLES_DIFFERENTES")
        try:
            carte = profondeur_en_metres(image.data, image.height, image.width,
                                         image.encoding, image.step)
        except ValueError as erreur:
            return self._refuser("PROFONDEUR_ILLISIBLE", detail=str(erreur))
        k = Intrinseques(self.info.k[0], self.info.k[4], self.info.k[2], self.info.k[5])

        sortie = Detection3DArray()
        sortie.header.stamp = msg.header.stamp
        sortie.header.frame_id = self.repere
        for detection in msg.detections:
            if not detection.results:
                continue
            hypothese = detection.results[0].hypothesis
            if hypothese.score < self.score_min:
                continue
            c, b = detection.bbox.center.position, detection.bbox
            mesure, motif = mesurer(carte, (c.x - b.size_x / 2, c.y - b.size_y / 2,
                                            c.x + b.size_x / 2, c.y + b.size_y / 2),
                                    k, self.z_min, self.z_max)
            if mesure is None:
                self._refuser(motif, hypothese.class_id)
                continue
            point = PointStamped()
            point.header = msg.header
            point.point.x, point.point.y, point.point.z = mesure.centre(self.rayon_max)
            try:
                # À la date de l'image, pas « maintenant » : la base bouge pendant l'inférence.
                tf = self.tampon.lookup_transform(self.repere, msg.header.frame_id,
                                                  Time.from_msg(msg.header.stamp))
            except TransformException as erreur:
                self._refuser("TF_ABSENTE", hypothese.class_id, detail=str(erreur)[:160])
                continue
            fixe = tf2_geometry_msgs.do_transform_point(point, tf).point
            stable = self.filtre.ajouter(hypothese.class_id, t, (fixe.x, fixe.y, fixe.z))
            if stable is None:
                # Un silence ne dit pas si l'objet est absent ou si la détection est trop
                # lente : il faut `n` mesures en `age_max_s`, soit 3,4 Hz par défaut.
                self._refuser(self.filtre.motif, hypothese.class_id,
                              mesures=self.filtre.mesures, attendues=self.filtre.n)
                continue
            sortie.detections.append(self._vers_3d(sortie.header, hypothese, stable, mesure))
        if sortie.detections:
            self.pub.publish(sortie)

    @staticmethod
    def _vers_3d(entete, hypothese, point, mesure) -> Detection3D:
        objet = Detection3D()
        objet.header = entete
        objet.bbox.center.position.x, objet.bbox.center.position.y, \
            objet.bbox.center.position.z = (float(v) for v in point)
        objet.bbox.center.orientation.w = 1.0
        objet.bbox.size.x = objet.bbox.size.y = mesure.largeur_m
        objet.bbox.size.z = mesure.hauteur_m
        resultat = ObjectHypothesisWithPose()
        resultat.hypothesis = hypothese
        resultat.pose.pose = objet.bbox.center
        objet.results.append(resultat)
        return objet


def main() -> None:
    rclpy.init()
    noeud = Localisateur()
    try:
        rclpy.spin(noeud)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
