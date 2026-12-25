"""
Model asset registry. ``manage.py fetch_models`` installs any model that is missing
from the model directory and verifies the SHA-256 pins below.

Licences (verify again before commercial launch -- see docs/COMPLIANCE.md):
  * face_landmarker.task      Google MediaPipe model bundle, Apache-2.0 terms
  * efficientdet_lite0.tflite Google MediaPipe / TF model zoo, Apache-2.0
  * sface.onnx                OpenCV Zoo SFace, Apache-2.0 (training-data provenance
                              is discussed in opencv_zoo issues #313/#318 -> legal review)
  * minifasnet_v2.onnx, minifasnet_v1se.onnx
                              MiniFASNet weights from minivision-ai/Silent-Face-Anti-Spoofing (Apache-2.0
                              repository), ONNX export published by github.com/yakhyo/face-anti-spoofing.
                              Training data is not published by the authors -> legal review
  * campplus_voxceleb.onnx    WeSpeaker CAM++ (large margin), Apache-2.0 as tagged on
                              huggingface.co/Wespeaker/wespeaker-voxceleb-campplus-LM; trained on VoxCeleb
                              (WeSpeaker states dataset terms, CC BY 4.0, follow the weights -> attribute)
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
        'object_detector', 'efficientdet_lite0.tflite',
        'https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/latest/efficientdet_lite0.tflite',
        '4b59100025bea1235a84c1038879a6cccc9f6c49f5e41144e91e74d99e780993',
        'COCO object detection: phones, books, laptops, extra persons', required=False),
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
    'liveness_context_27': ModelSpec(
        'liveness_context_27', 'minifasnet_v2.onnx',
        'https://github.com/yakhyo/face-anti-spoofing/releases/download/weights/MiniFASNetV2.onnx',
        'b32929adc2d9c34b9486f8c4c7bc97c1b69bc0ea9befefc380e4faae4e463907',
        'passive liveness, close crop (Silent-Face MiniFASNetV2, Apache-2.0)', required=False),
    'liveness_context_40': ModelSpec(
        'liveness_context_40', 'minifasnet_v1se.onnx',
        'https://github.com/yakhyo/face-anti-spoofing/releases/download/weights/MiniFASNetV1SE.onnx',
        'ebab7f90c7833fbccd46d3a555410e78d969db5438e169b6524be444862b3676',
        'passive liveness, wide crop (Silent-Face MiniFASNetV1SE, Apache-2.0)', required=False),
    'speaker_embedder': ModelSpec(
        'speaker_embedder', 'campplus_voxceleb.onnx',
        'https://huggingface.co/Wespeaker/wespeaker-voxceleb-campplus-LM/resolve/'
        'c5e01c6fcffcce160861e7e79782828320192b5c/voxceleb_CAM%2B%2B_LM.onnx',
        '1068e4ac3a76bb9c769e6816ef30bf89363f6e966f1d938210cb8ed4038f8e93',
        'speaker embedding to notice a second voice (WeSpeaker CAM++)', required=False),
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
