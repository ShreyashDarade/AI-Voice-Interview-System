# AI Voice Interview

Voice interviews for hiring teams. A recruiter pastes a job description, edits the drafted rubric and questions, and sends a link. The
candidate talks with an AI interviewer in the browser and can solve coding exercises there. The recruiter gets the recording, the transcript and a drafted scorecard in which
every score quotes the candidate, plus integrity observations to judge. **A person decides.**

It serves two kinds of people, each with their own app after signing in: **hiring teams** create jobs, share links and review results;
**students** pick a job and practise with the same interviewer, then get feedback on every answer. Invited candidates need no account.

| | |
|---|---|
| **Interviewer** | Gemini Live or OpenAI Realtime, 24 languages, interruptible, reconnects without losing the conversation |
| **Coding** | Python and JavaScript in a sandbox inside the candidate's browser; the interviewer asks about the submitted code |
| **Resumes** | PDF, Word, ODT, RTF, LaTeX, Markdown, HTML, text and pictures; every value read by the model must occur in the document |
| **Scorecard** | Typed output; each quote is checked against the transcript in code; every score can be overridden |
| **Integrity** | On-server camera analysis, liveness hint, second voice, ID check, phone as second camera, screen sharing, hash-chained log, accommodations. No emotion analysis |
| **Models** | Bring your own key (Google, OpenAI, Anthropic, Mistral, Groq, xAI, DeepSeek, OpenRouter). Each model is tried with the key; only those that answer are listed. The platform has no keys of its own |
| **Integration** | Greenhouse, Lever and Ashby, documented API, signed webhooks, organisation roles, audit log, retention and erasure |

## Start

Requirements and commands: [docs/OPERATIONS.md](docs/OPERATIONS.md). In short: fill in `backend/.env`, then

```bash
cd backend  && python manage.py liquibase update        # the detection models are in the repository
daphne -p 8000 config.asgi:application          # and, separately: python manage.py procrastinate worker
cd frontend && npm install && npm run dev       # http://localhost:5173
```

**Put it on the internet from this computer:** `python deploy/publish.py` (free Cloudflare tunnel, see Operations).

Sign up, and the app asks for an AI key first. Without one nothing else opens.

## Find your way

| Path | What |
|---|---|
| `backend/db/changelog/` | The schema, owned by Liquibase |
| `backend/interview/` | Voice bridge, prompt, recorder, speech detection, interview socket |
| `backend/proctoring/` | Detectors, risk engine, sessions, webhooks |
| `backend/llm/` | Providers, model factory, rubric and exercise drafting, scoring, resume reading |
| `backend/integrations/` | Applicant tracking systems |
| `backend/models/` | Detection models, checksums in `proctoring/vision/model_assets.py` |
| `backend/hiring/`, `backend/accounts/`, `backend/core/` | Jobs and invites; organisations and access; interviews and results |
| `backend/resume/` | Offline resume parser ([README](backend/resume/README.md)) |
| `frontend/src/candidate/`, `frontend/src/pages/` | Interview room; recruiter app |
| `deploy/` | publishing from one computer, nginx, images, alerts, PostgreSQL failover |

**File names.** Django's own names stay (`models.py`, `views.py`, `serializers.py`, `urls.py`, `consumers.py`, `services.py`, `tasks.py`). Every
other module is snake_case and says what is in it: `audio_recorder.py`, `transcript_scoring.py`.

[Architecture](docs/ARCHITECTURE.md) (design, estimates, trade-offs) | [API](docs/API.md) | [Operations](docs/OPERATIONS.md) |
[Compliance](docs/COMPLIANCE.md) | [Framework research](docs/reports/Framework%20options%20and%20feature%20gaps.md)

## Before real candidates

* Attention and reading detectors are heuristics. Calibrate them on your own data and test for bias across skin tones, lighting, glasses
  and head coverings. Observations are for review, never proof.
* AI scoring of interviews is not validated against job performance. Keep the human decision, and get legal advice for your countries.
* Use paid keys: free tiers may train on what candidates say. Have the model licences reviewed ([Compliance](docs/COMPLIANCE.md)).
* Liquibase 5 is under the Functional Source License: free to use here, not open source in the OSI sense.
