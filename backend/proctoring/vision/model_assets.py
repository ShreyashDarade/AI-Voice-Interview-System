"""
Model asset registry. ``manage.py fetch_models`` installs any model that is missing
from the model directory and verifies the SHA-256 pins below.

Licences (verify again before commercial launch -- see docs/COMPLIANCE.md):
  * face_landmarker.task      Google MediaPipe model bundle, Apache-2.0 terms
  * rfdetr_nano_int8.onnx     Roboflow RF-DETR Nano, Apache-2.0, trained on COCO. Our own export of the official weights:
                              ``RFDETRNano().export(format='onnx')`` with rfdetr 1.14.0, then onnxruntime
                              ``quantize_dynamic(op_types_to_quantize=['MatMul', 'Gemm'], per_channel=True, weight_type=QInt8)``
  * facenox_antispoof.onnx    facenox/face-antispoof-onnx (MiniFASNet V2-SE), Apache-2.0; trained on CelebA-Spoof, whose own
                              terms are for research -> legal review
  * sface.onnx                OpenCV Zoo SFace, Apache-2.0 (training-data provenance
                              is discussed in opencv_zoo issues #313/#318 -> legal review)
  * redimnet2_b3.onnx         PalabraAI/redimnet2 B3 (MIT, weights of March 2026, trained on VoxBlink2, VoxCeleb2 and CN-Celeb2). Our own
                              export of the official b3-vb2+vox2+cnc2_v0-lm.pt with torch.onnx (opset 17), audio in, embedding out
Deliberately NOT used: Ultralytics YOLO (AGPL-3.0) and InsightFace pretrained
weights (non-commercial).
"""
from __future__ import annotations

import hashlib
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelSpec:
    key: str
    filename: str
    url: str
    sha256: str
    purpose: str
    required: bool = True


MODEL_SPECS: dict[str, ModelSpec] = {
    'face_landmarker': ModelSpec(
        'face_landmarker', 'face_landmarker.task',
        'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task',
        '64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff',
        'face detection, 478 landmarks, blendshapes (gaze/blink/mouth), head-pose matrix'),
    'object_detector': ModelSpec(
        'object_detector', 'rfdetr_nano_int8.onnx', '',
        '9a03f95828540b2f7edaa9779446163f9a279a72c160631a57d23849ce5efe1f',
        'phones, books, laptops, screens and people in view (RF-DETR Nano, Apache-2.0)', required=False),
    'face_embedder': ModelSpec(
        'face_embedder', 'sface.onnx',
        'https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx',
        '0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79',
        'face embedding for identity continuity (same person throughout)', required=False),
    'speech': ModelSpec(
        'speech', 'silero_vad.onnx',
        'https://github.com/snakers4/silero-vad/raw/v6.0/src/silero_vad/data/silero_vad.onnx',
        '597d30b3ec076608d059477bb14cfeffdf951bf5cae370d38f65d33bbfe82004',
        'speech detection for audio-visual consistency and answer timing (MIT)'),
    'liveness': ModelSpec(
        'liveness', 'facenox_antispoof.onnx',
        'https://raw.githubusercontent.com/facenox/face-antispoof-onnx/2b0a221fda633ac0aa0b0797b578580ecbbb4f81/models/best/98.20/best_model.onnx',
        'af2381b88f38769222ed93379e12444e2a50814575de1c46170de570c55a42b6',
        'passive liveness (MiniFASNet V2-SE by Facenox, Apache-2.0)', required=False),
    'speaker_embedder': ModelSpec(
        'speaker_embedder', 'redimnet2_b3.onnx', '',
        '2ed063bce2b6c5ebcfeda917f58e294d4a449fcaeec4c4cb293d64298859281c',
        'speaker embedding to notice a second voice (ReDimNet2 B3, MIT)', required=False),
}


def model_path(model_dir: str | os.PathLike, key: str) -> Path:
    return Path(model_dir) / MODEL_SPECS[key].filename


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


_verified: dict[tuple[str, float, int], bool] = {}


def verify(model_dir, key: str) -> bool:
    """Checksum the file once per version of it (hashing ~40 MB on every health check would be wasteful)."""
    p = model_path(model_dir, key)
    try:
        st = p.stat()
    except FileNotFoundError:
        return False
    stamp = (str(p), st.st_mtime, st.st_size)
    if stamp not in _verified:
        _verified[stamp] = sha256_file(p) == MODEL_SPECS[key].sha256
    return _verified[stamp]


def available(model_dir) -> dict[str, bool]:
    return {k: verify(model_dir, k) for k in MODEL_SPECS}


def fetch(model_dir, key: str, force: bool = False, timeout: int = 180) -> Path:
    spec = MODEL_SPECS[key]
    dest = model_path(model_dir, key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not force and verify(model_dir, key):
        return dest
    if not spec.url:
        raise RuntimeError(f'{spec.filename} is our own export and comes with the repository: git checkout -- backend/models/{spec.filename}')
    tmp = dest.with_suffix(dest.suffix + '.part')
    req = urllib.request.Request(spec.url, headers={'User-Agent': 'proctoring-model-fetch/1'})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, 'wb') as f:  # noqa: S310 (pinned https URLs)
        while chunk := r.read(1 << 20):
            f.write(chunk)
    if sha256_file(tmp) != spec.sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f'Checksum mismatch for {spec.filename}; refusing to install')
    tmp.replace(dest)
    return dest
