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
"""Recadrage du scan : le cadre change, et rien d'autre."""

from __future__ import annotations

import math
import sys
from pathlib import Path

PARENT = Path(__file__).resolve().parent.parent
if str(PARENT) not in sys.path:
    sys.path.insert(0, str(PARENT))

from clawbot_sim.scan_cadre import recadrer  # noqa: E402
from sensor_msgs.msg import LaserScan  # noqa: E402


def _scan(cadre: str = "clawbot/laser_link/lidar") -> LaserScan:
    scan = LaserScan()
    scan.header.frame_id = cadre
    scan.angle_min = -math.pi
    scan.angle_max = math.pi
    scan.angle_increment = 2.0 * math.pi / 4
    scan.range_min = 0.05
    scan.range_max = 10.0
    scan.ranges = [1.0, 2.0, 3.0, 4.0]
    return scan


def test_le_cadre_est_reecrit():
    """Le cadre scopé de Gazebo devient celui de l'URDF."""
    assert recadrer(_scan()).header.frame_id == "laser_link"


def test_les_distances_sont_recopiees():
    """Une seule valeur modifiée : changer une distance fausserait la mesure.

    `ranges` est un array('f') : on le compare en liste, pas en objet numpy/array.
    """
    assert list(recadrer(_scan()).ranges) == [1.0, 2.0, 3.0, 4.0]


def test_la_geometrie_et_les_bornes_sont_conservees():
    source = _scan()
    copie = recadrer(source)
    assert (copie.angle_min, copie.angle_max, copie.angle_increment) == (
        source.angle_min, source.angle_max, source.angle_increment)
    assert (copie.range_min, copie.range_max) == (source.range_min, source.range_max)


def test_une_copie_n_est_pas_une_alias():
    """Le scan d'origine ne doit pas être modifié : d'autres nœuds le lisent."""
    source = _scan()
    recadrer(source).ranges.append(5.0)
    assert len(source.ranges) == 4
