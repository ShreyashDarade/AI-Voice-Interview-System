# Compliance & privacy design

> Engineering notes, **not legal advice**. Regulatory statements come from desk research on 2026-10-05; items marked
> ⚠ were not independently verified. Have counsel review before launch in each jurisdiction.

## What the system does with personal data

| Data | Stored? | Where / how long | Notes |
|---|---|---|---|
| Live video frames | **No** (analysed in memory) | – | Never forwarded to an LLM or third party. |
| Violation stills (JPEG ≤ 640 px) | Yes, bounded | `Evidence`, `PROCTOR_EVIDENCE_RETENTION_DAYS` (30) | ≤ `max_evidence_per_session` (40); SHA-256 bound into the audit chain; downloadable only by the owning tenant. |
| Face embedding of the candidate (identity template) | Session only | `detector_state['identity']` | **Wiped when the session ends** (complete / terminate / expire). |
| Voice embedding of the candidate (second-voice check) | **No** | process memory, at most a quarter of an hour after the last connection | Compared on our own server. Never written, never sent. |
| Pictures for the ID check | **No** | – | Compared in memory; only the outcome (face, name, readable) is kept with the session. |
| Phone camera stills (if the job asks for it) | Only at flagged moments | `Evidence`, 30 days | Same limits as the main camera. |
| Code written in exercises | Yes | with the interview | Runs in the candidate's browser; the submission goes to the voice and scoring model. |
| Practice interviews of students | Yes | their own space, 90 days or until deleted | Seen by nobody else. Stills of flagged moments, 30 days; no identity, liveness or voice comparison. |
| Voluntary fairness answers | Yes | `core_fairnessanswer`, with the interview | Only totals leave the database; groups under 5 are withheld, and the figures change at most once a week, by 10 people or more. A team that holds whole interviews with invented people could still narrow them down. |
| Embedding of an integrator-supplied reference photo | Session only | `reference_embedding` | The photo itself is discarded immediately; embedding wiped at session end. |
| Event log (signals, lifecycle) | Yes | `ProctorEvent`, `PROCTOR_SESSION_RETENTION_DAYS` (90) | Hash-chained. Contains numbers (confidence, durations), no images. |
| Consent (time, version, IP) | Yes | on the session | Required before the session can start. |
| Candidate text sent to a text model | Redacted of e-mail, phone and URLs | the provider chosen for scoring and drafting | The organisation's own key and contract. Only providers whose key the organisation has added are ever used. |
| Interview audio | Yes (`RECORDING_ENABLED`) | `Recording`, `PROCTOR_SESSION_RETENTION_DAYS` (90) | Sent live to the voice provider the organisation chose (Google or OpenAI); the consent text names it. Use a paid key: free-tier content may be used to improve the provider's products. |
| Transcript, drafted scores, decisions | Yes | until the interview is erased or expires | Scoring sees the transcript with the name masked; never the resume, video or integrity data. |
| Screen stills (only if the job asks for screen sharing) | Only at flagged moments | `Evidence`, 30 days | The latest still is held in memory. |
| Resume text & parsed data | Yes | `Resume`, 90 days | Text and page pictures go to the drafting model. Page pictures can show a photo or date of birth; the stored result does not contain them. Protected attributes (DOB, gender, marital status, nationality, photo) are dropped by the resume engine. |

Erasure: "Erase this person" on a candidate's profile (with resumes that were uploaded and never used), "Erase" for people who never started, "Delete" for a whole space with all its data, and
"Erase this interview" or `DELETE /api/interviews/<id>/erase/`. The last one deletes the interview, recording, transcript, scores, events,
stills and resume. The daily `proctoring.purge` job enforces retention. Backups keep erased data for up to 7 days more, then it is gone from them as
well; after restoring a backup, erase the people again who were erased since (docs/OPERATIONS.md, "Erasure and retention").

## Deliberate non-features

* **No emotion, stress, "confidence", personality or micro-expression inference.** The EU AI Act prohibits emotion
  recognition in workplace and education contexts (Art. 5(1)(f), in force since 2 Feb 2025). Blendshapes are used only
  for gaze/blink/mouth *geometry*, never to infer feelings.
* **No room scans / 360° environment sweeps** (a US court held a public university's room scan unconstitutional,
  *Ogletree v. Cleveland State*, 2022; ⚠ later appellate history unverified).
* **No automatic rejection from soft evidence.** Ambiguous cases route to human review; abandonment never fails a candidate.
* **No protected-attribute inference** from resumes or video.
* **No covert capture:** nothing is scored before consent + start.

## Requirements → where the code supports them

| Requirement | Support |
|---|---|
| **GDPR Art. 9** (face used for identification is special-category data) – explicit consent / legal basis, DPIA, EU residency | Consent gate (`consent_required`, versioned); identity checks are policy-optional and can be turned off per session (`disable_detectors: ["identity"]`); deploy in an EU region; DPIA checklist below. |
| **GDPR Art. 22** (solely automated decisions) | Soft evidence → `review`; only policy-configured hard conditions terminate; every termination is explainable (`report.summary.top_reasons`, timeline) and appealable by the integrator via the events/evidence API. |
| **GDPR Art. 17** erasure / retention | Erase action, daily purge job, evidence TTL, biometric wipe. |
| **EU AI Act** (proctoring & employment screening are Annex III high-risk; logging, human oversight, bias testing, technical documentation) – ⚠ the "Digital Omnibus" reportedly moved the Annex III deadline to 2 Dec 2027; Art. 50 transparency unchanged | Tamper-evident event log; `review` verdict + webhooks for human oversight; policy fingerprint/version in every report for reproducibility; evaluation harness is on the roadmap (not done). |
| **Illinois BIPA** (notice, written consent, public retention schedule, destruction) | Consent record; retention schedule = this document + env vars; templates destroyed at session end. |
| **Illinois AI Video Interview Act** (notify, explain, consent *before* the interview, delete within 30 days on request) | Consent before start; erasure endpoint; the integrator must present the explanation text (backend returns `consent_version`). |
| **Illinois HB 3773 (from 1 Jan 2026)** – notice when AI influences employment decisions | Integrator responsibility; report supplies the factors. |
| **NYC Local Law 144** (annual independent bias audit, candidate notice) | The fairness report gives selection rates and impact ratios by sex, ethnicity and age band. The audit itself must come from an independent auditor. |
| **ADA / accommodations** | Named accommodations (`relaxed_gaze`, `assistive_technology`, `reference_notes`, `shared_space`) stored on the session and shown in the report. |
| **FCRA exposure** for scoring (Eightfold action) | We expose *evidence for review*, not a hiring score; keep it that way in downstream use. |
| **Security** | API keys stored as SHA-256 + constant-time compare; per-session scoped, short-lived HMAC candidate tokens; signed + sequence-numbered telemetry; tenant isolation (404 for foreign sessions); WS Origin validation; SSRF-guarded webhooks; frame size/rate limits and JPEG header checks before decode; no API key in URLs (Gemini key is sent by the SDK in a header). |

## Consent text

The candidate page (`frontend/src/candidate/Flow.tsx`) shows all of this. If you build your own page, it is the minimum:

1. That video and audio are analysed *during* the interview by software to detect rule violations, and what is checked
   (face presence, gaze/head direction, objects such as phones, identity continuity, browser activity).
2. That **no emotion or personality inference** is performed.
3. What is stored (still images at flagged moments, event log), for how long, who can see it, and how to request deletion.
4. That a human reviews flagged sessions and that the candidate can contest a result.
5. How to request an accommodation *before* the interview.

## DPIA checklist (starting point)

- [ ] Lawful basis and consent wording per jurisdiction · [ ] Region/residency of DB, Redis and evidence storage
- [ ] Retention values set (`PROCTOR_*_RETENTION_DAYS`) and documented · [ ] Processor agreements (hosting, Gemini voice)
- [ ] Bias evaluation across skin tones, lighting, glasses, head coverings, mobility aids (**not yet provided by this repo**)
- [ ] Human-review procedure and candidate appeal path · [ ] Breach response · [ ] Model licence review (below)

## Model licences (verify before commercial launch)

| Model | Use | Licence | Caveat |
|---|---|---|---|
| Silero VAD `silero_vad.onnx` | speech detection | MIT | – |
| MediaPipe `face_landmarker.task` | landmarks, gaze, head pose | Apache-2.0 terms (Google) | ⚠ confirm the bundle terms for your use. |
| RF-DETR Nano `rfdetr_nano_int8.onnx` (Roboflow, 2026, own 8-bit export) | phones, books, screens, people | Apache-2.0 | Trained on COCO. |
| MiniFASNet V2-SE `facenox_antispoof.onnx` (facenox/face-antispoof-onnx, 2026) | liveness hint | Apache-2.0 | Trained on CelebA-Spoof, whose own terms are for research → legal review. |
| ReDimNet2 B3 `redimnet2_b3.onnx` (PalabraAI, 2026, own ONNX export) | second voice | MIT | Trained on VoxBlink2, VoxCeleb2 and CN-Celeb2 → attribute them, legal review. |
| Tesseract English | resumes, ID text | Apache-2.0 | – |
| OpenCV Zoo `SFace` | same face throughout, ID document | Apache-2.0 | **Switched off** (`PROCTOR_ENABLE_IDENTITY`). Weights of 2021, and their training data is questioned in opencv_zoo issues #313/#318. In December 2026 there was no newer free model with a commercial licence: InsightFace's are non-commercial, AuraFace is of 2024. |
| **Not used**: Ultralytics YOLO (AGPL-3.0, network use triggers copyleft), InsightFace pretrained weights (non-commercial) | – | – | Do not swap these in without a commercial licence. |
