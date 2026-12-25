# Proctoring: framework options and feature gaps (as of 2026-12-25)

## Key Question 1: What do proctoring services offer that our engine lacks?

### Takeaway
The main gaps are screen-share capture, a pre-session room scan, a second (phone) camera, document-to-face ID verification, passive liveness/deepfake detection, lockdown and a human live proctor. A more urgent local gap: the React frontend contains no reference to the proctoring app, so much of the engine's browser telemetry has no sender in that UI.

### Cited Findings
Local code (read directly in this repository):
- The engine's `BrowserTelemetryDetector` handles visibility, focus, fullscreen, clipboard, context menu, devtools, displays, camera, shortcut and env events, and classifies virtual-camera labels by regex — [backend/proctoring/detectors/events.py](../../../backend/proctoring/detectors/events.py)
- `frontend/src` has no match for "proctor"; `InterviewPage.jsx` only calls `getUserMedia`, listens for `visibilitychange`, `blur`, `contextmenu` and `copy`, and reports through `reportCheating`. No `getDisplayMedia`, fullscreen, display or keyboard-lock calls were found — [frontend/src/pages/InterviewPage.jsx](../../../frontend/src/pages/InterviewPage.jsx)
- Object detection flags only `cell phone`, `book`, `laptop`, `tv` and `person` — [backend/proctoring/detectors/environment.py](../../../backend/proctoring/detectors/environment.py)

Vendors (mostly vendor marketing or search summaries of it; self-reported):
- Proctorio: several ID tiers (card-in-frame capture, OCR name match, third-party or live-agent validation, institution-supplied photo); optional desk/room scan including mobile; screen recording; encrypted recordings; browser-level and device-level lockdown tiers — [Proctorio](https://proctorio.com/solutions/integrity), [changelog](https://changes.proctorio.com/), [privacy notice](https://proctorio.com/privacy)
- Respondus Monitor: optional second camera on a phone joined by QR code, no app install, listed as beta in the 2026-02-02 release — [how-to](https://support.respondus.com/hc/en-us/articles/48518482528667-How-to-Require-a-Second-Camera-for-a-Respondus-Monitor-Exam), [release notes](https://support.respondus.com/hc/en-us/articles/46225824562459-Respondus-Monitor-Release-February-2-2026); LockDown Browser is its separate secure browser — [Respondus](https://web.respondus.com/he/lockdownbrowser/)
- Meazure Learning / ProctorU: Guardian secure browser (blocks local apps, periodically checks for unpermitted software), ID verified against the name and photo on record, live proctor tier (Live+) — [Live+](https://www.meazurelearning.com/products/proctoru-online-proctoring/live-plus), [Review+](https://www.meazurelearning.com/exam-technology/proctoru-online-proctoring/review-plus), [Queen's University guide](https://www.queensu.ca/registrar/meazure-learning)
- Mercer Mettl: phone as second camera with disconnect alerts, kiosk-mode secure browser, live human invigilator (the page found appears old) — [Mettl](https://mettl.com/online-remote-proctoring/)
- Talview: secure browser (blocks screen recording and tab switching, can freeze the screen), 360-degree room check, hybrid live proctoring, face-to-government-ID verification — [interview proctoring](https://www.talview.com/en/interview-proctoring), [ID verification](https://www.talview.com/blog/identity-verification-for-online-exam-proctoring-in-2026). Its "99.9%" detection figure is unverified marketing — [Talview](https://www.talview.com/en/automated-proctoring)
- Sherlock AI (interview-focused): claims to flag AI copilots (by response timing and linguistic patterns), secondary devices, virtual audio devices, lip-sync mismatch, synthetic voices and manipulated video; integrates with Zoom, Meet and Teams; leaves decisions to humans — [Sherlock AI](https://withsherlock.ai/), [blog](https://www.withsherlock.ai/blog/how-sherlock-ai-stops-invisible-interview-cheating)
- Honorlock: third-party pages report room scan, AI-triggered live proctor pop-in, browser extension lockdown and second-device detection through audio; they conflict on whether a side camera exists — [Talview comparison (competitor)](https://www.talview.com/blog/best-proctoring-solutions-in-2026-a-comprehensive-guide), [InterviewFox (third party)](https://interviewfox.ai/interview-proctoring/honorlock-proctoring-monitoring)

### Inferences
Comparison (Yes = offered/claimed; "Ours" is based on the component list and the code checked):

| Feature | Ours | Who offers it | Feasibility in our web app |
|---|---|---|---|
| Face presence/count, gaze, pose | Yes | most | have it |
| Phone / book / screen detection | Yes (COCO classes only) | most | have it |
| Identity continuity | Yes (SFace) | most | have it |
| Document ID to face match | No | Proctorio, Meazure, Talview | medium: OCR + face match; document authenticity is hard, a paid IDV service is the realistic route |
| Passive liveness / anti-spoof | No | Talview and IDV vendors | medium (see Q2) |
| Deepfake / synthetic voice detection | No (heuristic AV desync only) | Sherlock AI, Talview (claims) | hard; no permissively licensed option found |
| Screen share + recording | No | Proctorio, Respondus, others | easy with `getDisplayMedia` |
| Session video/audio recording for review | Stills only | most | easy with MediaRecorder (storage and retention cost) |
| Room scan (guided 360) | No | Proctorio, Talview, Meazure | easy as a recorded pre-check for human review |
| Second camera (phone via QR) | No | Respondus, Mettl | medium: QR token + second WebSocket/WebRTC stream |
| Lockdown / secure browser | No | Respondus, Meazure, Proctorio, Mettl, Talview | not achievable in a normal web page; needs a desktop app or extension |
| Live human proctor / intervene | Not found | Meazure, Mettl, Talview, Honorlock | medium: live viewer, pause/message controls |
| Second voice / speaker detection | Not listed | Honorlock, Sherlock | medium: VAD + diarization |
| AI-copilot / answer-timing analysis | Answer-timing detector (events.py) | Sherlock AI | partial |
| Earbuds, smartwatch detection | No (not COCO classes) | claimed by some | needs a custom-trained detector and labelled data |

Priority for an AI voice interview product: (1) wire the frontend to the existing engine (webcam frames, telemetry, consent), (2) screen share with `displaySurface` enforcement, fullscreen and multi-display check, (3) passive liveness, (4) second-voice detection, (5) human review UI with recording, (6) phone second camera and room scan, (7) ID check.

### Gaps
- No official Honorlock page was retrieved (fetched URL returned 404).
- No independent accuracy or false-positive benchmarks were found for any vendor's interview-fraud or deepfake claims.
- The statement that earbuds/smartwatches are not COCO classes is from general knowledge of the COCO 80-class list, not a fetched page.
- I did not audit every engine file, so "Ours: No/Not found" for live proctor and recording should be confirmed against the code.

## Key Question 2: Which libraries/models fit, and what is the verdict per component?

### Takeaway
Keep MediaPipe, SFace, the feed checks and the in-house policy/audit layer; replace EfficientDet-Lite0 with an Apache-2.0 transformer detector run through onnxruntime; add a MiniFASNet liveness model. Avoid Ultralytics YOLO (AGPL), InsightFace/AdaFace pretrained weights without a paid licence, and Gaze360-trained gaze weights (research only).

### Cited Findings
Versions (PyPI JSON, fetched 2026-12-25):
- mediapipe 1.5.0 (2026-12-18), Apache-2.0, `py3-none` wheels for win_amd64, win_arm64, manylinux_2_28 x86_64/aarch64 (not tied to a CPython ABI) — [PyPI](https://pypi.org/pypi/mediapipe/json)
- opencv-python-headless 5.1.0.95 (2026-11-17), Apache-2.0, abi3 wheels for Windows and Linux — [PyPI](https://pypi.org/pypi/opencv-python-headless/json)
- onnxruntime 1.32.0 (2026-11-13), MIT, requires >=3.11, cp313 wheels for Windows and Linux — [PyPI](https://pypi.org/pypi/onnxruntime/json)
- torch 2.16.0 (2026-12-17), cp313 wheels for win_amd64 and manylinux — [PyPI](https://pypi.org/pypi/torch/json)
- rfdetr 1.14.0 (2026-12-23), Apache-2.0, >=3.11, pure-Python wheel — [PyPI](https://pypi.org/pypi/rfdetr/json)
- ultralytics 8.4.255 (2026-12-24), AGPL-3.0 — [PyPI](https://pypi.org/pypi/ultralytics/json)
- insightface 2.2 (2026-12-15), >=3.10 — [PyPI](https://pypi.org/pypi/insightface/json)
- uniface 4.7.0 (2026-12-22), MIT, >=3.11,<3.15 — [PyPI](https://pypi.org/pypi/uniface/json)
- supervision 0.34.2 (2026-12-22), MIT; trackers 2.7.1 (2026-11-27), Apache-2.0 — [supervision](https://pypi.org/pypi/supervision/json), [trackers](https://pypi.org/pypi/trackers/json)
- silero-vad 6.3 (2026-11-23), MIT; pyannote.audio 4.2.0 (2026-12-03), MIT, >=3.11; sherpa-onnx 2.0.4 (2026-12-09), Apache — [silero](https://pypi.org/pypi/silero-vad/json), [pyannote](https://pypi.org/pypi/pyannote.audio/json), [sherpa-onnx](https://pypi.org/pypi/sherpa-onnx/json)
- The PyPI package named `l2cs` is an unrelated query-syntax rewriter for Amazon CloudSearch, not L2CS-Net. Do not `pip install l2cs` — [PyPI](https://pypi.org/project/l2cs/)

MediaPipe:
- Face Landmarker bundles BlazeFace short-range, a 478-landmark mesh and a 52-blendshape model, with an optional facial transformation matrix; no deprecation notice on the page — [docs](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker)
- EfficientDet-Lite0 is COCO-trained (80 labels); MediaPipe's docs point to RF-DETR Nano or EfficientDet-Lite2 for higher accuracy — [docs](https://developers.google.com/edge/mediapipe/solutions/vision/object_detector)

Detectors:
- RF-DETR: detection Nano to Large and all segmentation sizes are Apache-2.0; XL/2XL (and some other sizes) are under Roboflow's PML 1.0; published latencies are T4 GPU only — [repo](https://github.com/roboflow/rf-detr)
- D-FINE: code Apache-2.0, pushed 2026-12-09; its README warns that Objects365-trained or -pretrained checkpoints (`*_obj365`, `*_obj2coco`) should not be assumed commercially cleared — [repo](https://github.com/Peterande/D-FINE)
- RT-DETR repo: Apache-2.0, pushed 2026-12-04 — [repo](https://github.com/lyuwenyu/RT-DETR)
- YOLOX: Apache-2.0 but last push 2025-06 and last PyPI release 0.3.0 (2022); OpenCV Zoo ships a YOLOX ONNX under Apache-2.0 — [repo](https://github.com/Megvii-BaseDetection/YOLOX), [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_yolox)

Face recognition:
- OpenCV Zoo SFace files are Apache-2.0; YuNet is MIT; the zoo was pushed 2026-10-20 — [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface), [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
- OpenCV's tutorial gives SFace LFW accuracy 99.60% and cosine threshold 0.363 — [tutorial](https://github.com/opencv/opencv/blob/4.x/doc/tutorials/dnn/dnn_face/dnn_face.markdown). Ours uses 0.28 (change) and 0.30 (reference) — [identity.py](../../../backend/proctoring/detectors/identity.py)
- InsightFace code is MIT; pretrained models are non-commercial research only; commercial use of packs such as `buffalo_l` needs a separate licence — [repo](https://github.com/deepinsight/insightface#license)
- AdaFace weights need an MSU licence for commercial use; SCRFD training data (WIDER FACE) is non-commercial — [UniFace licence attribution](https://github.com/yakhyo/uniface/blob/main/docs/license-attribution.md)

Liveness:
- Silent-Face-Anti-Spoofing: Apache-2.0; MiniFASNet 0.41-0.43M params, 80x80 input; last push 2023-10-03 (dormant, not archived) — [repo](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing)
- UniFace wraps MiniFASNet liveness, gaze and head pose on ONNX Runtime (CPU/CUDA extras); it lists MiniFASNet, MobileGaze and HeadPose weight terms as "Unverified" — [repo](https://github.com/yakhyo/uniface), [attribution](https://github.com/yakhyo/uniface/blob/main/docs/license-attribution.md)
- InsightFace 2.2 adds/updates a Python liveness check (default threshold `standard`, 0.95); InsightFace offers commercial licensing — [repo](https://github.com/deepinsight/insightface), [services](https://insightface.ai/services)

Gaze:
- L2CS-Net: MIT code, last push 2024-02, installed from GitHub, weights on Google Drive trained on Gaze360/MPIIGaze — [repo](https://github.com/Ahmednull/L2CS-Net)
- The Gaze360 licence covers database and models for research only and forbids commercial use, including models trained on it — [LICENSE](https://github.com/erkil1452/gaze360/blob/master/LICENSE.md)

Deepfake:
- DeepfakeBench is CC BY-NC 4.0 (non-commercial), last push 2025-08 — [repo](https://github.com/SCLBD/DeepfakeBench)

### Inferences
Verdicts:

| Component | Verdict | Library / version / licence | Py 3.13, Win + Linux, maintenance |
|---|---|---|---|
| Face count / head pose / gaze | KEEP | mediapipe 1.5.0, Apache-2.0 (bump within `>=1.0,<2`) | py3-none wheels, both OSes, very active. Do not move to L2CS-Net (licence, dormant) |
| Object detection | REPLACE | RF-DETR Nano (`rfdetr` 1.14.0, Apache-2.0), exported to ONNX and run on onnxruntime 1.32.0 (MIT) so torch is export-time only. Alternative: D-FINE-N COCO-only checkpoint | yes / both / active. Benchmark CPU latency against Lite0 first; keep a config switch |
| Identity continuity | KEEP | cv2.FaceRecognizerSF, opencv-python-headless 5.1.0.95, Apache-2.0 | abi3, both, active. Recalibrate thresholds (ours are below OpenCV's 0.363) |
| Frozen / looped / static feed | KEEP | own code (thumbnail differencing) | no maintained library searched for or found; `supervision` does not cover it |
| Passive liveness / anti-spoof | ADD, as WRAP | MiniFASNet ONNX (Apache-2.0 upstream) behind our detector interface, on onnxruntime; UniFace 4.7.0 (MIT) as the packaged option. Paid InsightFace licence if stronger guarantees are needed | yes / both; upstream dormant, wrapper active. Treat as a corroborating signal, not a hard strike, until calibrated |
| Audio-visual desync | KEEP, augment | silero-vad 6.3 (MIT) for speech presence; pyannote.audio 4.2.0 or sherpa-onnx 2.0.4 for second-speaker detection | yes / both (check torch-based deps at install) / active |
| Browser telemetry | KEEP server side; BUILD the client | standard web APIs (Q3) | n/a |
| Policy/risk scoring | KEEP | own code | domain logic; rules engines were not researched |
| Hash-chained audit log | KEEP | own code | not researched; no clear reason to replace |
| Evidence stills | KEEP | own code | add retention/encryption |
| Consent and accommodations | KEEP | own code | domain/legal logic |
| Deepfake detection (new) | DEFER / buy | no permissive maintained open option found | use a vendor API if required |

- Avoid: Ultralytics YOLO (AGPL-3.0 network-use obligations unless an Enterprise licence is bought); YOLOv5/8-Face weights (GPL-3.0 upstream).
- `supervision`/`trackers` add little: there is normally one person in frame.
- COCO-pretrained weights of any detector inherit dataset-provenance questions; RF-DETR's pretraining data should be checked by legal before shipping.

### Gaps
- Actual install on Python 3.13 was not tested for any package; support is inferred from wheel tags and `requires_python`.
- RF-DETR/D-FINE CPU latency and ONNX export on our hardware were not measured.
- The licence of the MiniFASNet weights as redistributed (UniFace says "Unverified") and the training-data provenance of SFace and MobileGaze were not established. MobileGaze is likely Gaze360-trained (from general knowledge, not verified), so avoid it until checked.
- InsightFace liveness model licence text was not found; assume it falls under the non-commercial model terms.
- The MediaPipe model card (accuracy, intended-use limits) was not fetched. MediaPipe 1.x release notes were not reviewed for breaking changes.
- Lip-sync models (e.g. SyncNet-type) were not researched.

## Key Question 3: Which browser-side features can use standard web APIs?

### Takeaway
Screen share with surface checking, fullscreen enforcement, multi-display detection and keyboard capture are all buildable, but several are Chromium-only and all are bypassable, so they are corroborating signals rather than lockdown.

### Cited Findings
- `getDisplayMedia()` tracks report `displaySurface` as `monitor`, `window` or `browser`; not all browsers support all types — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/MediaTrackSettings/displaySurface)
- Window Management API (`screen.isExtended`, `getScreenDetails()`): experimental, not Baseline, secure context, permission-gated; `isExtended` returns `false` when the permission is blocked — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/Window_Management_API)
- `requestFullscreen()` needs a user gesture, is not Baseline, the user can exit with Esc, and `fullscreenchange` reports it — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/Element/requestFullscreen)
- `navigator.keyboard.lock()`: experimental, not Baseline, HTTPS, user activation, top-level context, limited to keys the OS grants — [MDN](https://developer.mozilla.org/en-US/docs/Web/API/Keyboard/lock)
- In Chrome, keyboard lock works only in JavaScript-initiated fullscreen; long-press Esc always exits; a permission is required since Chrome 130 — [Chrome docs](https://developer.chrome.com/docs/capabilities/web-apis/keyboard-lock)

### Inferences
- Screen share: require `monitor`; re-prompt if `displaySurface` is anything else or undefined; treat the track `ended` event as a violation.
- Multi-display: use `screen.isExtended` (no detail needed); record "unknown" for unsupported browsers or denied permission instead of "single screen".
- Require a supported Chromium browser for high-stakes sessions, with a human-review path and accommodation override elsewhere.
- Phone second camera needs only `getUserMedia` on the phone plus a QR-encoded single-use token.
- A web page cannot block other applications, overlay-style AI copilots or a second device; that needs a desktop secure client.

### Gaps
- Per-browser version tables were not retrieved (MDN compat tables did not render in fetches).
- Behaviour of `getDisplayMedia` against overlay tools that hide themselves from screen capture was not researched.
