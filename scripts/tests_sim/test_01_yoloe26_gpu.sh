#!/bin/bash
# test_01_yoloe26_gpu.sh — Étape 3, Test 1 :
# Vérifie sur l'image clawbot/lab-desktop:humble-yoloe26, avec --network none et --gpus all :
#   1. GPU CUDA visible (torch.cuda.is_available() == True)
#   2. Compatibilité cv2, cv_bridge, rclpy, torch, ultralytics, numpy < 2
#   3. Chargement hors-ligne de BackendYoloe (yoloe-26s-seg.pt + mobileclip2_b.ts) en 960 px
#   4. Détection positive sur image contenant une balle rouge et 0 détection sur image vide
#   5. Latence d'inférence GPU mesurée
set -euo pipefail
RACINE=$(cd "$(dirname "$0")/../.." && pwd)
IMAGE=${CLAWBOT_IMAGE_YOLOE:-clawbot/lab-desktop:humble-yoloe26}
SORTIE=${1:-$RACINE/docs/preuves/2027-01-02-saisie/etape3-yoloe26}
mkdir -p "$SORTIE"

docker run --rm --network none --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$RACINE":/ws -w /ws --entrypoint bash "$IMAGE" -lc '
set -eo pipefail
source /opt/ros/humble/setup.bash
python3 - << "PYEOF"
import json, os, sys, time
import cv2
import cv_bridge
import numpy as np
import rclpy
import torch
import ultralytics

sys.path.insert(0, "/ws/yolo_node")
from yolo_node.backend import BackendYoloe

assert int(np.__version__.split(".")[0]) < 2, f"numpy >= 2: {np.__version__}"
assert torch.cuda.is_available(), "CUDA indisponible dans le conteneur"

modele = os.environ["CLAWBOT_YOLOE_MODELE"]
encodeur = os.environ["CLAWBOT_YOLOE_ENCODEUR"]
backend = BackendYoloe(modele, encodeur, {"balle_rouge": "red ball"}, taille=960)
assert backend.device == "cuda", f"device inattendu: {backend.device}"

# Image 640x480 avec sphère rouge ombrée 3D posée sur un sol (rendu Lambertien + reflet + ombre)
img_balle = np.full((480, 640, 3), 185, dtype=np.uint8)
img_balle[260:, :] = (160, 165, 170)  # sol gris clair
cv2.ellipse(img_balle, (332, 315), (42, 12), 0, 0, 360, (110, 112, 115), -1)  # ombre portée
yy, xx = np.mgrid[0:480, 0:640]
cx, cy, r = 320.0, 275.0, 45.0
dx, dy = (xx - cx) / r, (yy - cy) / r
dist2 = dx * dx + dy * dy
mask = dist2 <= 1.0
nz = np.sqrt(np.clip(1.0 - dist2, 0.0, 1.0))
# Lumiere venant du haut a gauche
lambert = np.clip(-0.45 * dx - 0.55 * dy + 0.70 * nz, 0.15, 1.0)
spec = np.clip(-0.45 * dx - 0.55 * dy + 0.70 * nz, 0.0, 1.0) ** 24
b = np.clip(15 * lambert + 180 * spec, 0, 255).astype(np.uint8)
g = np.clip(18 * lambert + 180 * spec, 0, 255).astype(np.uint8)
red = np.clip(235 * lambert + 200 * spec, 0, 255).astype(np.uint8)
img_balle[mask] = np.stack([b[mask], g[mask], red[mask]], axis=-1)

# Image 640x480 vide (même mur + sol, sans balle)
img_vide = np.full((480, 640, 3), 185, dtype=np.uint8)
img_vide[260:, :] = (160, 165, 170)

# Warmup GPU
_ = backend.inferer(img_balle)

durees = []
det_balle = []
for _ in range(5):
    t0 = time.monotonic()
    det_balle = backend.inferer(img_balle)
    durees.append((time.monotonic() - t0) * 1000.0)
det_vide = backend.inferer(img_vide)

bilan = {
    "gpu": torch.cuda.get_device_name(0),
    "torch": torch.__version__,
    "ultralytics": ultralytics.__version__,
    "numpy": np.__version__,
    "device": backend.device,
    "taille": 960,
    "latence_ms_mediane": round(sorted(durees)[len(durees) // 2], 2),
    "detections_balle": det_balle,
    "detections_vide": det_vide,
    "ok": len(det_balle) >= 1 and any(d["class"] == "balle_rouge" for d in det_balle) and len(det_vide) == 0,
}
print(json.dumps(bilan, ensure_ascii=False, indent=2))
if not bilan["ok"]:
    sys.exit(1)
PYEOF
' | tee "$SORTIE/test_01_yoloe26_gpu.json"
