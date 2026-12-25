# Architecture

High-level design first, then the low-level decisions. Every behaviour described here is implemented; what is not is listed
at the end.

## 1. Requirements

**What it does.** A recruiter turns a job description into a rubric and questions, and invites candidates with a link. The
candidate consents, checks camera and microphone, shows an ID if the job asks for one, talks with an AI interviewer and solves coding
exercises. The recruiter gets a recording, a
transcript, a drafted scorecard with verified quotes and a list of integrity observations, and records a decision. External
systems do the same through the API and webhooks.

| Functional requirement | Where |
|---|---|
| One account, two spaces: hiring team (owner, recruiter, reviewer) and student practice | 4.12, 4.14 |
| Jobs with rubric and questions, drafted by AI, edited by people; coding exercises | 4.8 |
| Invitations by link, at any time or at a fixed one; new link, withdraw, reschedule | 4.13 |
| Resume needed for every interview, read completely, orders to an AI inside it removed | 4.9 |
| Spoken interview in 24 languages that survives lost connections and a failing model | 4.3 |
| Live warnings with pictures; observations for a person to judge | 4.7 |
| Scorecard whose quotes are checked; decisions only by people; feedback letter; candidate profile | 4.5 |
| Bring your own AI key; one switch changes the provider; a cap protects the bill | 4.6 |
| Applicant tracking systems, API, signed webhooks | 4.10 |
| Erase an interview, a person, an invitation or a whole space; automatic deletion after a set time | 4.17 |

**Targets.** Assumed, because nobody has given numbers yet. Change them here first, then redo section 2.

| | Target |
|---|---|
| Load | 1,000 interviews a day, 30 minutes each, over a 10-hour day |
| Interviewer reply | p95 under 2 s after the candidate stops speaking |
| Scorecard | within 5 minutes of the end |
| Availability | 99.9% a month (43 minutes) for starting and continuing interviews |
| Losing one API process | interviews continue after a reconnect of under 10 s; at most the current sentence is lost |
| Recovery | RPO 1 hour for database and files (hourly dump and file copy), RTO 30 minutes. The copies are on the same host: until they are copied elsewhere, a lost disk loses both |

## 2. Estimates

| Quantity | Calculation | Result |
|---|---|---|
| Concurrent interviews | 1,000 x 0.5 h / 10 h, peak 3x | 50 average, **150 peak** |
| Frames to analyse | 150 x 2/s | 300/s |
| CPU for frames | 300/s x ~70 ms | **~21 cores at peak** |
| Upload per candidate | 2 x 60 KB + 32 KB/s audio | ~1.2 Mbit/s, 180 Mbit/s at peak |
| Download per candidate, while the interviewer speaks | 24,000 samples/s x 2 bytes = 48 kB/s | 384 kbit/s; 58 Mbit/s if all 150 heard it at once, about half that if it speaks half the time |
| Database | state poll every 4 s, heartbeat every 8 s, state save every 15 s, telemetry | 100-200 small queries/s at peak |
| Rows per interview | assumed: 80 turns (`core_transcriptturn`), 100 events (`proctoring_proctorevent`), up to 60 stills (`proctoring_evidence`), one each of interview, session, scorecard and resume with their competency scores | ~250 rows, **~250,000 a day** |
| Database size | 80 turns x 0.5 kB + 100 events x 1 kB (two 64-character hashes, details, indexes) + 60 stills x 0.3 kB + plan, session state, scorecard and resume text ~60 kB | ~0.25 MB each, **~0.25 GB a day, ~22 GB** at 90 days |
| Storage | 12 MB audio + up to 2.4 MB stills + resume, 90 days | ~15 MB each, **~1.4 TB** |
| Voice model sessions | one per interview | 150 concurrent (provider quota) |

**Conclusion.** The bottleneck is CPU for camera analysis, then the provider's session quota. The queries and the size of the
database are not close to a limit. So the API tier scales out, and PostgreSQL stays one primary with a standby for failover.

Two things do grow with that tier. Each API and worker process may open `DB_POOL_MAX` (16) connections, and Compose allows
200 (`max_connections`): nine API replicas and six workers could ask for 240, so set `DB_POOL_MAX=8` in `backend/.env` before
going that far. And at 22 GB an hourly dump kept for 7 days is 168 dumps (about 1 TB if each compresses to a third): change
to continuous archiving, or a managed PostgreSQL with point-in-time recovery, well before then. The row and size figures are
worked out from the tables, not measured.

*70 ms is a planning figure.* Measured on the development PC (12 threads, busy with other work at the same time) with
two API processes, real camera pictures over sockets and eight people using the app:

| Interviews at once | Frames analysed / skipped | Candidate counted as seen | Lists of the app, half / 95% |
|---|---|---|---|
| 4 | 171 / 59 | 95% of the time | 0.2 s / 0.6 s |
| 6 | 229 / 115 | not measured | 0.2 s / 0.9 s |
| 10 | 329 / 250 | not measured | 0.3 s / 1.1 s |

No socket was lost and no request failed in any of the three. Measure `proctor_frame_seconds` on your own hardware. `MAX_CONCURRENT_INTERVIEWS=20` per process means 40 frames/s,
or about 3 cores: plan 4 vCPUs per replica and 8 + 1 replicas for the peak above.

## 3. High-level design

```
 candidate / recruiter browser                       integrator (ATS)
        |  HTTPS, WSS (one origin)                        | HTTPS + API key
        v                                                 v
 +---------------------------- web: nginx ------------------------------+
 |  serves the React app; balances /api /_allauth /ws over the replicas  |
 |  to the one with the fewest connections                               |
 +-----------------------------------------------------------------------+
        |                                  |
        v                                  v
 +-- api replica 1 --+            +-- api replica N --+          Gemini Live or
 | Daphne (ASGI)     |            |                   | <------> OpenAI Realtime
 |  REST             |            |                   |
 |  interview socket |            |                   |
 |  vision model pool|            |                   |
 +--------+----------+            +---------+---------+
          |        \                       /   |
          |         +---- Redis ----------+    |      push between replicas, cache, rate limits
          v          (when REDIS_URL is set)   v      (without REDIS_URL: polling and PostgreSQL)
 +-------------------- PostgreSQL ----------------------+        object storage or volume
 | business data, hash-chained event log, job queue     |        recordings, stills, resumes
 +-------------------------+----------------------------+
                           ^
                  workers (Procrastinate)  --> text model (scorecards), webhooks, ATS, e-mail, retention
```

| Part | Technology | Why |
|---|---|---|
| Schema | Liquibase 5, formatted SQL | Reviewed SQL with a rollback for every change; Django migrations are switched off |
| Jobs and schedules | Procrastinate on PostgreSQL | A job commits in the same transaction as the change that caused it. No broker to run |
| Accounts | django-allauth headless | Session cookie + CSRF, password reset and e-mail confirmation without own code |
| Voice | google-genai and openai, direct | The researched frameworks add a media server or lack reconnects (docs/reports) |
| Typed model output | Pydantic AI | One interface for eight providers, with validation and retry |
| Code exercises | CodeMirror and Pyodide in a sandboxed frame | Candidates' code never reaches a server, so there is no code-execution service to secure |
| Database failover | Patroni with etcd, multi-host connection string | The client finds the primary; no proxy in between |
| Speech detection | Silero VAD on onnxruntime | Proctoring must not depend on a remote model |
| Webhooks | Standard Webhooks signatures | Receivers verify with an existing library |
| Observability | Prometheus, Alertmanager, structlog JSON, Sentry | Alerts in `deploy/alerts.yml`, sent by webhook or e-mail |

### 3.1 What is redundant, and what is not

| Part | Copies | When one is lost |
|---|---|---|
| API | 2 or more behind the balancer | requests go to the other one; candidates reconnect by themselves. Tried: the process of a running interview was killed and the interview went on |
| Workers | 2 of each of three kinds (`default, ai, maintenance`; `webhooks`; `realtime`), so that slow receivers or models cannot hold up the 10 s sweep. One of each on one computer | a job of a killed worker starts again within about two minutes (`jobs.rescue`) |
| PostgreSQL | 1, or primary and standby with `docker-compose.ha.yml` | standby takes over; without it, restore the hourly dump |
| Recordings, stills, resumes (`media` volume) | **1**, or a bucket (`S3_BUCKET`) | restore the hourly copy: up to an hour of files is lost. With a bucket, what the bucket keeps; switch versioning on |
| Redis | with `REDIS_URL` set: 1 in Compose, and **needed** | signing in, signing up and password letters fail until it is back (django-allauth counts them in the cache). Way out: a managed Redis with failover behind one address, or no `REDIS_URL`, and the cache is a PostgreSQL table |
| Web server | 1 per host | holds no state; run one per host behind the load balancer or CDN of your provider |
| AI provider | every provider with a key | the next model, then the next provider, also in the middle of an interview |

One computer with a tunnel (section 3.3) has two API processes, but one of everything else. It is for trials and small teams.

### 3.2 What is cached, and what is not

| Data | Where | How long |
|---|---|---|
| Web app files (names contain a hash) | browser and CDN | 1 year, immutable |
| Python for coding exercises (12 MB) | browser and CDN | 7 days |
| Pages (`index.html`) | nowhere, checked with an ETag | a new version shows at the next load |
| Answers of the API | nowhere (`private, no-store`) | they are about one person or team |
| Lists in the open app | memory of the browser (TanStack Query) | 10 to 60 s; every change of one's own refreshes what it touches |
| Vision models, session baseline | memory of the API process | the life of the process or session |
| Rate-limit counters | Redis, or a PostgreSQL table | their window |

There is no cache in front of the database on purpose: the estimate is 100 to 200 small indexed queries a second, and a stale verdict or
decision would be worse than a slow one. If analytics becomes heavy, cache it per team for 60 s or move it to a read replica first.

### 3.3 On one computer, through Cloudflare

```
 visitor --HTTPS--> Cloudflare --tunnel--> cloudflared --> Caddy 127.0.0.1:8080 --+--> API 127.0.0.1:8011
                                                             web app, headers     +--> API 127.0.0.1:8012 --> PostgreSQL <-- 3 workers
```

`deploy/publish.py` starts and watches all of it. No port is open to the network. The visitor's address comes from the header that Cloudflare
sets, and anything a visitor claims about it is discarded.

## 4. Low-level design

### 4.1 Who owns a session

`proctoring_proctorsession.owner_conn` holds the id of the one socket that owns the session. It is changed under a row lock.

* **attach** sets the new owner, resumes a paused session and tells the previous owner to close (4009).
* **disconnect** pauses the session only if the closing socket is still the owner. A late disconnect of a replaced socket, on this
  replica or another, therefore changes nothing.
* **start** happens once. Coming back after a break never starts a session again, so the gap, its length and the original start stay on record.
* **heartbeat** answers `ok`, `replaced` or `ended`, and resumes a session that was paused for silence.
* A change made elsewhere (recruiter ends the interview, another replica takes over) is **pushed** through the channel layer and
  **polled** every 4 seconds. The push is for speed, the poll for correctness.

```
created -> preflight -> active <-> paused -> completed | terminated | expired
             consent     start     30 s silent or          not back in time (to a person, never "fail")
                                   connection lost
```

**Time to come back.** A candidate who drops has 90 s. Once their browser has opened the page again they have up to 3 more
minutes for the camera check, but the break never grows past 15 minutes in all. When the platform or the AI provider was the
cause (every place taken, or no interviewer) the session waits up to 30 minutes, counted over the whole interview, the time
is given back, and the return is not counted against the candidate.

### 4.2 One interview socket

Microphone, camera, telemetry and the voice model share a socket and must not delay each other:

* **Microphone (tag 1):** recorder, voice bridge and speech detector, directly in the receive loop.
* **Camera (tag 2):** at most one frame is in analysis, in a thread pool; a frame that arrives meanwhile is dropped, never queued.
* **Events:** an ordered, bounded queue with its own task. The pipeline has a lock because frames run in threads.
* **Database calls** use the default thread pool and a connection pool of `DB_POOL_MAX`, not Channels' single shared thread.

### 4.3 Voice bridge (`interview/voice_bridge.py`)

The base class owns reconnecting, buffering and instructions; `gemini_voice.py` and `openai_voice.py` translate one provider each. OpenAI
sessions cannot be resumed, so there every reconnect starts with the recap.

Reconnects with the last resumption handle on GoAway (at a turn boundary, or 5 s before the deadline) and on errors, with backoff.
Microphone audio is buffered for 4 s meanwhile. After two failures with a handle it starts a fresh session with a recap of the
transcript. Context-window compression removes the 15-minute limit. Turn-taking and interruptions are the model's; the browser cancels
echo and drops unplayed audio on `interrupted`. The interviewer ends the call with a tool; the server closes after the goodbye has
been *heard*. A wrap-up instruction goes out one minute before the end, and a hard limit follows 5 minutes after it. When nobody has spoken for 30 s and no exercise is open, the interviewer asks whether the
candidate needs time, at most twice in a row.

### 4.4 Transcript and recording

Turns are stored when they end, timed by when they became audible. The recorder uses the microphone as its clock: the model
sends speech faster than real time, so its audio waits in a buffer that drains at playback speed. Result: Ogg Opus, candidate left,
interviewer right, one file per connection.

### 4.5 Scoring (`llm/transcript_scoring.py`)

Runs as a job after the end. The model sees the rubric and the transcript with the candidate's name masked. It never sees the resume,
the video or integrity data. Each score needs quotes; code looks every quote up in the candidate's turns (fuzzy match, 88/100) and sends
the answer back if it is missing. After the last retry an unsupported score is withdrawn, not shown. "Not enough evidence" is a valid
result. Submitted code counts as evidence like a spoken answer. People can override every score, and only a signed-in person can record a decision.

### 4.6 Bring your own key (`llm/providers.py`, `llm/model_factory.py`)

The platform has no AI keys. Until an organisation adds one, the app shows only the key screen and the API answers 412 `ai_key_required`.

* **Which models a key can use.** The provider's list also names models that the key may not call. `check_key` therefore sends each candidate
  model one minimal request (voice models get a real live session) and keeps those that answer. A model that is overloaded or has used up its
  quota is listed with that label; a blocked one is not listed. This takes about half a minute and costs a fraction of a cent.
* **Which model does what.** `ModelFactory(tenant)` resolves `voice`, `scoring` and `drafting`: the owner's choice, or else a suggestion from
  the usable models. One switch at the top moves everything a provider can do to it (`PATCH {"provider": "openai"}`).
* **When a model fails.** Text tasks go on to two more models of the same provider, then to the best one of every other provider with a key.
  An interview does the same while it runs: out of quota moves on at once, other failures after the retries, and the new model continues from a
  recap. The candidate agrees to every provider that could be used; `plan.voice_providers` holds that list and nothing outside it is tried.
* **Storage (`accounts/encryption.py`).** AES-256-GCM with a key derived per customer and provider from the master key `STORED_SECRETS_KEY`. A value moved
  to another row does not open. The master key must be set in production, must differ from `SECRET_KEY`, and can be changed with
  `manage.py rotate_secrets`. Only the last four characters are ever returned, and responses about keys are never cached.
* **Changing keys or access** asks for the password again 15 minutes after signing in (`accounts/recent_login.py`).
* **Refused keys** (revoked, expired, leaked) are marked at the first refusal and not used until they are checked again.
* **The bill.** `accounts_aiusage` counts calls, tokens and voice minutes per day; owners can cap interview minutes a day.
* **Logs and crash reports** pass `api/log_redaction.py`: keys, tokens and the secret part of candidate links never reach them.

### 4.7 Proctoring engine

A plugin framework: `VisionExtractor` computes shared features once per frame; detectors turn them and browser events into `Signal`s;
the `RiskEngine` scores signals under a `Policy`. Only temporal state is in memory. The engine is rebuilt from stored events for every
decision, so a verdict can be reproduced from the log.

* **Risk:** `points = weight x confidence`, one count per cooldown, caps per category, a live score that decays and a cumulative one
  that does not. Strikes and thresholds escalate warn, flag, terminate, and never step back.
* **Fails closed:** a session does not start when its policy needs video and the models are missing. A clear verdict needs the candidate
  in the picture for at least 60% of the time (`min_video_coverage`); otherwise a person decides. Time is counted, not frames: what a busy server
  skips does not count against the candidate.
* **Ended by a person is not a broken rule:** when the team or an integrator ends an interview, the verdict is what was observed until then.
* **Fair:** gaze is measured against the candidate's own resting position. Accommodations switch off specific rules and appear in the report.
* **Tamper-evident:** each event's hash covers the previous one, a database trigger rejects updates, and webhooks carry the newest hash.

| Detector | Signals |
|---|---|
| `face_presence` | `face_missing`, `multiple_faces`, `face_out_of_frame` |
| `video_quality` | `camera_blocked`, `poor_video_quality` |
| `gaze`, `head_pose` | `gaze_off_screen`, `looking_down`, `head_turned_away` |
| `reading_pattern`, `periodic_glance` (experimental) | the same names |
| `objects` | `phone_detected`, `reference_material`, `additional_person` |
| `identity` | `identity_changed`, `identity_mismatch` |
| `feed_integrity` | `frozen_feed`, `static_image_suspected`, `feed_loop_suspected`, `frame_timing_anomaly` |
| `av_sync`, `response_latency` | `av_desync`, `latency_signature` |
| `video_presence` | `video_missing` |
| `liveness` | `spoof_suspected` |
| `second_voice` | `second_voice` |
| side camera | `side_camera_missing` and the object signals |
| `screen_share` | `screen_share_stopped`, `screen_share_partial` |
| `browser_telemetry` | `tab_hidden`, `window_blur`, `fullscreen_exit`, `clipboard_*`, `devtools_open`, `multiple_displays`, `virtual_camera`, ... |
| `client_integrity`, `connectivity` | `client_integrity`, `client_silent`, `device_changed`, `concurrent_session`, `disconnected`, `excessive_reconnects` |

To add one, write a class with `@register` in `proctoring/detectors/`, give its signals a `Rule` in `framework/policy.py`, and add a
label in `frontend/src/lib/format.ts`.

**Checks around the interview**

| Check | How | Limits |
|---|---|---|
| ID document (off, see COMPLIANCE.md) | portrait compared with the live face (SFace), text with the invited name (Tesseract). Outcome kept, pictures not | Says nothing about whether a document is genuine. Latin script only. Anything but a full match goes to a person |
| Phone as second camera | QR code with a one-session token; stills over `/ws/side-camera/` | Judged for people and phones; a missing phone is a signal |
| Objects | RF-DETR Nano (2026, 8 bits), every 1.5 s; a phone needs 2 of 4 looks | 266 COCO photos: 76 % of phones found (87 % of the larger ones), false alarm on 0.6 %. It does not know earphones, smart watches or tablets |
| Liveness | one MiniFASNet V2-SE (Facenox, 2026), every 2 s | Our sample: 9 of 11 replayed screens found, 3 of 15 printed photos, none of 11 real clips accused. A hint, not protection |
| Second voice | ReDimNet2 B3 voice embeddings (2026); the first ~9 s of speech are the reference | LibriSpeech with echo and noise, 20 speakers not used for the threshold: 18 s of another voice found in 20 of 20 sessions, 5 s of it in 11 of 20, no false report in 30 minutes. Whoever speaks first is the reference |

### 4.8 Coding exercises

A question can carry an exercise: task, function name, starter code, tests. The interviewer opens it with a tool call and stays quiet.
`public/runner.html` runs in a frame without origin, cookies or access to the page; each run is a worker that is stopped after 5 s
(JavaScript) or 10 s (Python). Runs and the submission are stored with the interview. The test results come from the candidate's browser,
so they can be forged: reviewers see the code itself, and the interviewer asks about it.

### 4.9 Resumes (`resume/`, `llm/resume_extraction.py`)

Rules read text and layout in a separate process with a time limit. Then a model looks at the text and the page pictures and sorts them into
jobs, schools and skills. Code drops every value that does not occur in the document, so nothing can be invented. When no model
answers, the result of the rules stays.

A resume is needed for every interview. It is untrusted: lines that give orders to an AI are taken out before the model reads the text, a value that
contains one is dropped, hidden text is never used, and the integrity check reports both to the hiring team. The model that scores the answers never
sees the resume.

### 4.10 Applicant tracking systems (`integrations/`)

One interface for Greenhouse, Lever and Ashby: link a job, preview and import candidates of a stage as invites, and write the score, the
decision (or that there is none yet) and a link back. Integrity data is never sent. Incoming webhooks are verified per connection.

### 4.11 Fairness report

After the interview a candidate may answer three voluntary questions. `core/fairness_report.py` turns them into selection rates and impact
ratios per group. Reviewers never see single answers, and small groups are withheld. The figures have no filters, count only interviews held to the
end, and change only after ten more people were decided on and at least seven days: two reports that differ by one person would give that person's
answer away.

### 4.12 Practice for students (`hiring/practice_services.py`, `llm/practice_coaching.py`)

A workspace (`proctoring_tenant.kind`) is a `company` or one person's `practice` space. One sign-in can have one of each; the page names the
space it means in the `X-Space` header, and the server checks membership. Behind the scenes a practice round is a job with one
invite in the student's own space, so the interview room, resumes, coding and scoring are the same code as for hiring.

* **Separation:** `HasTenant` lets a practice space reach only views that name it in `tenant_kinds`; companies cannot call `/api/practice/`.
* **No judgement:** under the `practice` policy a student sees the same warnings and pictures as a candidate, but nothing counts as a strike or ends the
  round, and no biometric check runs. What a company would have noticed is shown as a tip, only to the student.
* **Coaching:** after the scorecard a second job writes, per answer, what worked, what to change and a stronger version built only from what the
  student said, with [gaps] where a fact is missing. It is stored in `core_scorecard.coaching`.
* **Keys:** students bring their own AI key as well.

### 4.13 Interviews at a fixed time (`hiring/schedule_services.py`)

An invite may name a start. The candidate can come in 15 minutes before to check the camera; the session cannot start before the agreed minute or
later than the allowed delay plus 15 minutes, by the server's clock. A new time keeps the same link. Candidates get a calendar file, and the
page counts down in their own time zone.

### 4.14 Access

| Caller | Credential | Reaches |
|---|---|---|
| Student | session cookie + CSRF | their own practice space; no jobs, invites, analytics or API key |
| Owner, recruiter, reviewer | session cookie + CSRF | their organisation; writes by role |
| Everybody signed in | session cookie + CSRF | their password; leave a team; delete their account once they have no space |
| Integrator | `Bearer px_...` | their organisation; cannot record decisions, manage members or change keys |
| Candidate | invitation link, then a 4-hour token for one session | that interview only |

Changing keys, members, the webhook address or deleting a space asks for the password again. There is no admin site.

Endpoints are closed by default (`HasTenant`), and another organisation's object is a 404. Rate limits are shared between processes; those on
expensive actions take a lock per caller, so a parallel burst cannot pass them.

### 4.15 Data

`proctoring_tenant` is the root. `hiring_job` has `hiring_competency` and `hiring_jobquestion`; `hiring_invite` links a job to a
`core_interview`, which copies rubric and questions into `plan` so later edits do not change past interviews. An interview owns
`core_transcriptturn`, `core_recording`, `core_scorecard` with `core_competencyscore`, `core_humanreview` (append-only) and one
`proctoring_proctorsession` with its events and evidence.

**When the database grows:** a larger primary first; then a read replica for analytics and reports; then monthly partitions of
`proctoring_proctorevent`; sharding by `tenant_id` last. Every table already leads to a tenant.

### 4.16 What a hostile candidate or account can and cannot do

Everything from a browser is treated as made up. The limits are enforced on the server:

* **Sockets.** A message nobody can handle never costs a place: places are given back however a socket ends. One team can take half of the places,
  then one stays free for others. Sound faster than speech, screen pictures more than once a second and events beyond their share of the queue are dropped.
* **Signs of life** are whatever arrives, not only the page's own heartbeat. A screen that is never mentioned counts as not shared.
* **Pictures.** The size is read before anything is decoded, and a JPEG with bytes in unusual places is refused. A second camera counts only while new
  pictures arrive. Small things a candidate can cause at will use at most half of the picture budget.
* **Texts and files.** Patterns that run on strangers' text are bounded. A resume is read in a process of its own (four at a time, 30 s), counted in elements, lines and
  pages before memory is used, and stored under an ending that says what it is. Macros and parts loaded from elsewhere are refused.
* **The team's AI bill.** Six resume uploads per link, five submissions per exercise, 60 connections to the interviewer, and the time limit is checked before a paid session opens.
* **Settings from other software** (`policy_overrides`) are checked for name, type and range, and the detectors are built once before anything is stored.
* **Waiting** for a model, a file parser, a vendor or a name server never holds a database connection.

### 4.17 Erasure

`hiring/services.py` has one function each for an interview, an invitation that was never used, and a person; every endpoint calls them, so none
forgets the resume or the recording. Deleting a space closes it at once (members, keys and links stop working) and a job erases the files and
rows; the job can be repeated when it was interrupted. `proctoring.purge` does the same every night for whatever is past its date. Backups keep erased data for up to
7 more days (OPERATIONS, "Back up and restore").

## 5. Failure behaviour

| Failure | What happens |
|---|---|
| API replica dies or is replaced | sockets reconnect to another replica; the voice session resumes from its handle |
| Voice model unreachable | retries, then the next model and provider. If none answers, the session is held for up to 30 minutes and the time is given back; the page tries for 80 s by itself, and the link opens the interview again after that |
| Every place is taken | the page waits in line for up to 10 minutes; time lost this way during an interview is given back |
| Text model overloaded | the next usable model of the organisation; then 4 retries; then "failed" with a button to try again |
| Scoring job lost | after 30 minutes the scorecard is marked "failed", with the same button (`interviews.unscored`) |
| Redis down, `REDIS_URL` set | sign-in, sign-up and password letters fail; the other rate limits open, pushes are lost and sockets find changes by polling every 4 s. `/api/health/ready/` does not look at Redis, and no alert does |
| Slow webhook receiver | holds only a slot of the webhook workers; 8 retries over about a day |
| Workers down | jobs wait in PostgreSQL; the `JobsLate` alert fires. Without the `realtime` workers silent sessions are not paused or ended |
| PostgreSQL primary down | Patroni promotes the standby; pooled connections to the dead node are replaced. Measured on one machine: 0.5 s after the promotion, open sockets kept. With the plain `docker-compose.yml` there is one node, and the API reports not ready |

## 6. Trade-offs and what is not built

* **Vision runs inside the API process.** That saves moving frames, but ties sockets to CPU. If replicas become expensive, split the
  extractor into its own service: `FeatureExtractor` is the seam.
* **Liquibase and Django models are written separately.** `manage.py schema_check` fails when they disagree; CI runs it.
* **RF-DETR Nano instead of the faster EfficientDet-Lite0.** It finds 76 % instead of 42 % of the phones in 266 photos and raises far fewer false alarms, for
  about 0.2 s of CPU per look. It therefore looks every 1.5 s, not at every frame.
* **Announced, not built:** paid plans. The page exists and says "Coming soon"; there is no payment service behind it.
* **Not built:** deepfake detection (no model with clear terms and evidence), a locked-down browser (needs an installed program), interviews by
  phone, authenticity checks of ID documents (needs a verification service).
* **Accepted on purpose:**
  * Without a mail server (`EMAIL_HOST` empty) addresses are not verified, signing up tells whether an address has an account, and a join link
    works for whoever holds it for one day, so it can only make a recruiter or a reviewer.
  * An owner who is willing to hold whole interviews with invented people could still narrow down the fairness report.
* **Built but not run:** the Compose files (with the backup and Alertmanager services), S3 storage, and writing to a real ATS account.
