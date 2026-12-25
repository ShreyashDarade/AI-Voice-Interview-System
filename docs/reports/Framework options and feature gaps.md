# Swap the plumbing, then build hiring

Replace the platform's custom plumbing (LLM client, PDF reader, Gemini voice layer, voice activity detection, polling loops, webhook signing, logging and health checks), but keep the code that encodes judgment: proctoring policy, audit chain, date maths, integrity flags, probe plan, tenant keys and the SSRF guard. The larger shortfall is product, not frameworks. The research found no job and rubric model, evidence-linked scorecard with human override, candidate invite or recruiter review workflow, and these are what commercial AI interview platforms are built around. Proctoring has good server-side detection, but at the time of research the React frontend contained no reference to the proctoring app, so much of that engine had nothing feeding it. Two changes are urgent: PyMuPDF is AGPL-licensed, and the default Gemini Live model is deprecated with shutdown on 31 March 2027. Nothing here was run against a live Gemini API, a PostgreSQL database or a Liquibase install, and the repository was being rebuilt during writing, so component descriptions reflect the code as the research found it.

## Most custom code has a verdict, and about half stays

"Replace" means delete the custom code for a maintained package. "Wrap" means keep the logic and put a library around it. "Keep" means no suitable maintained option was found, or switching gains too little.

| Custom component | Verdict | Use instead or alongside |
|---|---|---|
| Django Channels voice bridge | Keep, rebuild its Gemini layer | [google-genai 3.12.0](https://pypi.org/project/google-genai/3.12.0/) |
| NumPy VAD, noise gate, echo gate | Delete | [Gemini server-side activity detection](https://aistudio.google.com/docs/live-api/capabilities) and browser echo cancellation |
| Multi-provider LLM client | Replace | [Pydantic AI](https://pypi.org/pypi/pydantic-ai-slim/json) |
| Transcript evaluation, question generator | Wrap | Typed output, quote verification, template fallback |
| PyMuPDF layout extraction | Replace | [pypdfium2](https://pypi.org/pypi/pypdfium2/json) |
| DOCX extraction | Keep | [python-docx](https://pypi.org/pypi/python-docx/json) |
| Section, education and experience rules | Wrap | Typed LLM extraction first, rules as cross-check |
| Date maths, SimHash duplicates, probe plan | Keep | None needed |
| Skills matcher | Keep, augment its data | [ESCO](https://esco.ec.europa.eu/en/use-esco) or [O*NET](https://www.onetcenter.org/license_agreements.html) |
| Hidden-text and injection flags | Keep, port | pypdfium2 |
| Face count, head pose, gaze | Keep | [MediaPipe](https://pypi.org/pypi/mediapipe/json) |
| Object detector (EfficientDet-Lite0) | Replace after benchmarking | [RF-DETR Nano](https://github.com/roboflow/rf-detr) on onnxruntime |
| Identity continuity (SFace) | Keep, recalibrate | [OpenCV SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) |
| Frozen, looped or static feed checks | Keep | No library found |
| Audio-visual desync | Keep, augment | [Silero VAD](https://pypi.org/pypi/silero-vad/json), [pyannote](https://pypi.org/pypi/pyannote.audio/json) for second speakers |
| Browser telemetry | Keep server, build client | Standard web APIs |
| Policy and risk scoring, audit chain, evidence stills, consent and accommodations | Keep | Add retention and encryption for evidence |
| Tenant API keys | Keep | Check that the hash comparison is constant-time |
| Candidate HMAC tokens | Replace, low priority | [PyJWT](https://pypi.org/project/PyJWT/) |
| Webhook outbox and SSRF guard | Keep | No maintained Django 6.1 package found |
| Webhook signature format | Replace | [Standard Webhooks](https://pypi.org/project/standardwebhooks/) |
| Delivery, watchdog and purge loops | Replace | [Procrastinate](https://pypi.org/project/procrastinate/) |
| DRF throttles | Keep | Point at a shared cache |
| Plain logging | Replace | [django-structlog](https://pypi.org/project/django-structlog/) |
| Health checks | Replace | [django-health-check 4.8.0](https://pypi.org/project/django-health-check/4.8.0/) |
| Local file storage | Keep until object storage is needed | [django-storages](https://github.com/jschneier/django-storages/blob/master/tox.ini) |
| Django migrations | Replace | [Liquibase](https://github.com/liquibase/liquibase/releases) |
| Missing: recruiter login, API schema, errors, metrics, pooling | Add | [django-allauth](https://pypi.org/project/django-allauth/), [drf-spectacular](https://github.com/tfranzel/drf-spectacular/blob/master/tox.ini), [sentry-sdk](https://github.com/getsentry/sentry-python/blob/master/tox.ini), [prometheus-client](https://pypi.org/project/prometheus-client/), [Django's built-in pool](https://docs.djangoproject.com/en/6.1/ref/databases/) |

## Voice and LLM code carry the urgent rewrites

**Keep the Channels bridge and call google-genai directly.** The app has one voice provider and an existing WebSocket protocol, and the missing behaviour (reconnect, context compression, interruption forwarding) is about 100 lines. Pipecat is the runner-up: a loopback test ran it under Daphne, but [version 1.19.0](https://pypi.org/project/pipecat-ai/1.19.0/) has no GoAway handling and pays off only if a multi-provider pipeline becomes a requirement. [LiveKit](https://docs.livekit.io/transport/self-hosting/deployment/) demands a media server and a new browser SDK, worthwhile only if WebRTC transport matters. [Vocode](https://pypi.org/project/vocode/0.1.113/) has not released since June 2024, and [TEN's licence](https://github.com/TEN-framework/ten-framework/blob/main/LICENSE) restricts competing deployments.

The upgrade has a trap. **google-genai 3.0 moved the default API version to `v1`, where the Live API does not exist**, so the client must set `v1beta` ([changelog](https://github.com/googleapis/python-genai/blob/main/CHANGELOG.md)). The target model is `gemini-live-1`, generally available since 16 December 2026, while the current default, the 2.5 native-audio preview, [shuts down on 31 March 2027](https://aistudio.google.com/docs/deprecations). Because the new model is days old, keep the ID in an environment variable with `gemini-4-live` as fallback.

Long interviews also depend on settings the bridge lacked. Without compression an audio session ends at **15 minutes**, and each connection lasts about **60 minutes** before the server sends GoAway, so the bridge must resume with the saved handle ([session management](https://aistudio.google.com/docs/live-api/session-management)). Delegate turn-taking to Gemini: keep streaming the microphone while the model speaks, enable echo cancellation, and flush queued playback on `interrupted` ([best practices](https://aistudio.google.com/docs/live-api/best-practices)). A silence window near 700 ms suits candidates who pause to think, though that is a starting value to tune. Proctoring images belong on their own server path, since video [cuts the uncompressed session limit to two minutes](https://aistudio.google.com/docs/live-api/session-management).

On the text side, **Pydantic AI replaces the hand-written client** with typed output, validators that force a retry and [provider fallback](https://pydantic.dev/docs/ai/core-concepts/output/). Avoid LiteLLM, which had malicious releases in [March](https://snyk.io/articles/poisoned-security-scanner-backdooring-litellm) and [October 2026](https://docs.litellm.ai/blog/security-incident-oct-21-2026). Send candidate data only through a paid Gemini key, because [free-tier content is used to improve Google products](https://aistudio.google.com/docs/pricing), and disable storage if using the Interactions API, which [retains requests by default](https://aistudio.google.com/docs/interactions-overview).

For resumes, pypdfium2 removes the [AGPL obligation](https://pypi.org/pypi/pymupdf/json) and, in a local check, still exposed invisible text and the properties needed to flag it. Its underlying library [is not thread-safe](https://pypdfium2.readthedocs.io/en/stable/python_api.html), so serialise calls, and test multi-column reading order on real files. Commercial parsers add [per-skill duration and recency, management months, average tenure, normalised titles and quality findings](https://developer.textkernel.com/tx-platform/v9/resume-parser/overview/parser-output/). Most of that follows from typed extraction plus the existing date maths, provided every extracted employer, degree and skill is checked against the source text. Keyword screening alone will not stop manipulation: about [1% of production resumes carry hidden injections](https://www.usenix.org/conference/usenixsecurity26/presentation/zhang-mohan), mostly without explicit instructions. Strip invisible text, give the model no tools, score verified facts and keep a human deciding ([OWASP](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)).

## Liquibase forces PostgreSQL, which settles the job queue

Liquibase can own the schema cleanly if every installed app's `MIGRATION_MODULES` entry is `None`, `liquibase update` applies the SQL, and a plain `manage.py migrate` then [creates content types and permissions](https://github.com/django/django/blob/6.1.4/django/core/management/commands/migrate.py). Never add `--run-syncdb`, which [would create the tables itself](https://code.djangoproject.com/ticket/27137). An existing database on current migrations is adopted with [`changelog-sync`](https://docs.liquibase.com/commands/utility/changelog-sync.html). No authoritative write-up of this Django pattern turned up, so it needs a live run. The main maintenance cost is writing SQL changesets after every Django or package upgrade that alters tables.

Version 5.0.5 needs [Java 17 or later and ships without database drivers](https://docs.liquibase.com/community/release-notes/5-0). It is also [no longer open source in the OSI sense](https://www.liquibase.com/blog/liquibase-community-for-the-future-fsl): the Functional Source License restricts competing commercial use. Use the official CLI or image, because the [pyliquibase wrapper downloads 4.21.1](https://pypi.org/project/pyliquibase/) by default.

Formatted SQL changelogs commit the project to PostgreSQL, which makes **Procrastinate the natural queue**: no broker, [cron schedules](https://procrastinate.readthedocs.io/en/stable/howto/advanced/cron.html), [persisted retries](https://procrastinate.readthedocs.io/en/stable/howto/advanced/retry.html) and plain SQL schema files Liquibase can apply. Django 6.1's own Tasks framework [ships no production backend](https://docs.djangoproject.com/en/6.1/topics/tasks/). The caveat matters on this Windows machine: Procrastinate treats [Windows as development only](https://procrastinate.readthedocs.io/en/stable/howto/basics/windows.html). [django-q2](https://pypi.org/project/django-q2/) is the fallback if SQLite must survive. Skip [django-prometheus](https://pypi.org/project/django-prometheus/) and [django-celery-beat](https://pypi.org/project/django-celery-beat/), whose releases exclude Django 6.1.

In proctoring, licences decide more than accuracy. Ultralytics YOLO is [AGPL](https://pypi.org/pypi/ultralytics/json), InsightFace's pretrained models are [non-commercial](https://github.com/deepinsight/insightface#license), and Gaze360-trained weights [forbid commercial use](https://github.com/erkil1452/gaze360/blob/master/LICENSE.md). The identity thresholds of 0.28 and 0.30 in the [identity detector](../../backend/proctoring/detectors/identity.py) sit below OpenCV's [suggested 0.363](https://github.com/opencv/opencv/blob/4.x/doc/tutorials/dnn/dnn_face/dnn_face.markdown) and need calibration on real sessions.

## The bigger gaps are workflow and capture

Leading vendors run one loop: job description, human-approved questions and rubric, invite, adaptive interview, evidence-linked scorecard, human decision, ATS write-back ([HireVue](https://www.hirevue.com/platform/ai-interviewer), [BrightHire](https://brighthire.com/blog/how-ai-interviewers-evaluate-and-score-candidates/), [Sapia](https://sapia.ai/platform/interview/)). These are vendor claims, none independently tested. Voice interviewing itself is now common, so the gap sits around the conversation. The priorities and effort sizes below are engineering judgment (S is days, M is one to three weeks, L a month or more).

| Missing capability, in build order | Effort | What it needs |
|---|---|---|
| Job definitions and competency rubric | M | Versioned rubric with anchored 1 to 5 levels, frozen once used |
| Evidence-linked scorecard with override | M | Quote verified against the cited turn; human decision stored separately |
| Candidate invites | S | Single-use expiring link, reminders, device check |
| Disclosure, consent, non-AI path, decision log | S | Versioned notice and append-only record |
| AI-drafted question bank | S to M | Nothing asked until approved |
| Recruiter dashboard with real accounts | M | Pipeline, review page, no API keys in the browser |
| Multi-language interviews | S | Language per job and invite |
| Recording and timestamped playback | M | Audio first, signed URLs, retention date |
| Analytics and adverse-impact export | M | Demographics stored apart from reviewers and the model |
| One ATS connector | L | Greenhouse or Ashby first |

Language coverage is cheap because Gemini Live supports [70-plus languages](https://aistudio.google.com/docs/live-api/capabilities), against vendor claims of 10 at [Ribbon](https://www.ribbon.ai/) and 30 at [Alex](https://www.alex.com/). Candidate feedback ([Sapia](https://sapia.ai/platform/interview/)), coding exercises ([HackerRank](https://www.hackerrank.com/release/fall-2026)) and phone or WhatsApp channels ([Alex](https://www.alex.com/)) are differentiators to add later. Candidate code must never execute inside the Django process.

On integrity, the first job is wiring the browser to the engine. The [telemetry detector](../../backend/proctoring/detectors/events.py) already handles focus, fullscreen, clipboard, displays and virtual cameras, while the [interview page](../../frontend/src/pages/InterviewPage.jsx) reported only a few of those signals through a separate call. Next comes screen sharing that requires a [whole-monitor surface](https://developer.mozilla.org/en-US/docs/Web/API/MediaTrackSettings/displaySurface), plus fullscreen and multi-display checks. [Multi-display detection](https://developer.mozilla.org/en-US/docs/Web/API/Window_Management_API) is experimental, so record "unknown" when it is unavailable. Then add passive liveness using [MiniFASNet](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing) as a corroborating signal (the upstream is dormant and packaged weight terms are [unverified](https://github.com/yakhyo/uniface/blob/main/docs/license-attribution.md)), second-voice detection and review recording.

Phone second camera ([Respondus](https://support.respondus.com/hc/en-us/articles/48518482528667-How-to-Require-a-Second-Camera-for-a-Respondus-Monitor-Exam)), room scan and live proctoring ([Meazure](https://www.meazurelearning.com/products/proctoru-online-proctoring/live-plus)) and ID-to-face checks ([Proctorio](https://proctorio.com/solutions/integrity)) follow. Two things should be bought or skipped. No permissive, maintained deepfake detector was found, and a web page cannot lock down a computer the way [dedicated secure browsers](https://web.respondus.com/he/lockdownbrowser/) do. No independent accuracy benchmark was found for any vendor's fraud or deepfake claims.

## Law and weak validation shape the scorecard

Do not build emotion or body-language scoring: European Commission guidance treats emotion recognition in recruitment as [prohibited](https://cms.law/en/gbr/legal-updates/eu-commission-issues-guidelines-on-prohibited-ai-practices-part-ii). Candidates must be [told they are talking to AI](https://artificialintelligenceact.eu/article/50/). The EU's high-risk duties for hiring apply from [2 December 2027](https://morganlewis.com/pubs/2026/06/eu-approves-delays-and-other-amendments-to-certain-eu-ai-act-obligations-what-businesses-should-know). New York City already requires an [annual independent bias audit, a public summary and candidate notice](https://www.nyc.gov/site/dca/about/automated-employment-decision-tools.page). Colorado's replacement law brings developer duties from **1 January 2027**, a week after this report's date, with notice, explanation after adverse decisions, human review and [three-year records](https://leg.colorado.gov/bills/SB26-189). This is product research, not legal advice, and counsel should review the webcam biometric processing.

The evidence for automated scoring is thinner than vendor pages suggest. Structured interviews rank highly as predictors, with [wide variability](https://resolve.cambridge.org/core/services/aop-cambridge-core/content/view/7CB1F7C86CB0D15328B3F07AD5F964E2/S1754942623000421a.pdf/structured-interviews-moving-beyond-mean-validity.pdf), but no study validating LLM-scored interviews against job performance was found, and a [preprint](https://www.preprints.org/manuscript/202607.1567) reports disagreement and scale-collapse problems. So the scorecard should allow "insufficient evidence", sample each judgment several times and report the spread, hide names and protected attributes from the model, and record model, prompt and rubric versions. A verified quote proves the candidate said it, not that it justifies the score.

## Conclusion

Adopting frameworks will make this platform smaller and safer, but it will not make it competitive. No library found supplies the objects that turn a voice demo into a hiring product: a job, a frozen rubric, a quote-backed score and an accountable reviewer. Those also carry most of the compliance load, so building them first serves both ends. A sensible order is to fix the licence and model deadlines, move the schema to PostgreSQL under Liquibase, build the job-to-decision loop, then connect and extend proctoring.

The research leaves real risk in verification. Package installs were only partly checked, voice code was tested against a local stand-in, and detector latency, PDF extraction quality and the Liquibase adoption path were not measured. Each needs a run against the real application before anyone calls it done.
