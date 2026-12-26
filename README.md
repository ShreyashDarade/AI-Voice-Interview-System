# AI Voice Interview

**An AI interviewer that talks with candidates in the browser.** You paste a job description, send a link, and get back the recording,
the transcript and a drafted scorecard in which every score quotes the candidate. **A person decides.**

![Welcome page: "Voice interviews for hiring teams, led by AI", with a recorded interview and its scorecard](docs/images/welcome.webp)

One account opens two kinds of spaces:

* **Hiring team:** create jobs, invite candidates, review the results. Invited candidates need no account.
* **Student:** name a job, practise with the same interviewer, and get advice on every answer.

[Take the tour](#take-the-tour) | [Features](#features) | [Start it](#start-it) | [Manage it](#manage-it) | [What things are called](#what-things-are-called) | [Documentation](#documentation)

> The pictures show the real app during real test interviews. Company, candidate and resume were made up for them, the candidate's voice is
> synthetic, and camera pictures are blurred.

## Take the tour

### 1. Welcome, sign in, choose a side

The front page plays like a film while you scroll: the steel cubes turn into sound bars, an eye, a score.

| | |
|---|---|
| ![Scrolling: sound bars built of steel cubes](docs/images/scroll-2.webp) | ![Scrolling: an eye built of steel cubes](docs/images/scroll-4.webp) |
| ![Sign in with e-mail and password](docs/images/login.webp) | ![Create an account](docs/images/signup.webp) |

After signing in you choose where to go. You can have both spaces with one account.

![Where do you want to go: hiring team or student](docs/images/choose-space.webp)

### 2. Bring your own AI key

The platform has no keys of its own. Paste a key from your provider; it is tried at once, and only models that answer are offered.

![Eight providers and a field for the key](docs/images/ai-key.webp)

### 3. Hiring team: create a job and invite

| Points to score, drafted from the description, all editable | Questions, and coding exercises with tests |
|---|---|
| ![Scored points with a weight and descriptions of weak, solid and outstanding](docs/images/rubric.webp) | ![Three questions, one with a coding exercise](docs/images/questions.webp) |
| **Invite someone:** any time or a fixed time, 24 languages, adjustments | **All jobs** |
| ![Invitation form](docs/images/invite.webp) | ![List of jobs](docs/images/jobs.webp) |

### 4. Candidate: the interview

| What happens to my data | Resume | Camera and microphone check |
|---|---|---|
| ![Consent page](docs/images/candidate-welcome.webp) | ![Resume upload](docs/images/candidate-resume.webp) | ![Device check](docs/images/device-check.webp) |

The steel loop belongs to the candidate's voice: it rests while they are silent and bursts open when they speak.

| Silent | Speaking |
|---|---|
| ![Interview room, the steel loop at rest](docs/images/interview-quiet.webp) | ![Interview room, the loop bursts into cubes](docs/images/interview-speaking.webp) |

Coding exercises open in the same room, in Python or JavaScript. The interviewer then asks about the code.

![Coding exercise with four of four tests passed](docs/images/coding.webp)

### 5. Hiring team: read the result and decide

Press a line or a quote to hear that moment. Your own scores replace the drafted ones.

![Result: recording, transcript, and scorecard with quotes](docs/images/result.webp)

**Integrity check.** What the camera, microphone and browser noticed, each with a time and a still picture, for a person to judge. In this test
a phone, a second person and an empty chair were shown to the camera on purpose, and the interview was ended by its rules.

![Integrity check: share of time looking at the screen, and observations with pictures](docs/images/integrity.webp)

| Candidate profile | Analytics |
|---|---|
| ![Everything about one candidate](docs/images/candidate-profile.webp) | ![Analytics](docs/images/analytics.webp) |

### 6. Student: practise

| Name the job and start | Advice after the round |
|---|---|
| ![Practice page](docs/images/practice.webp) | ![Feedback on each answer](docs/images/practice-feedback.webp) |

## Features

| | |
|---|---|
| **Interviewer** | Gemini Live or OpenAI Realtime, 24 languages, can be interrupted, reconnects without losing the conversation |
| **Coding** | Python and JavaScript in a sandbox inside the candidate's browser |
| **Resumes** | Needed for every interview. PDF, Word, ODT, RTF, LaTeX, Markdown, HTML, text and pictures; every value read by the model must occur in the document; orders to an AI hidden inside are removed |
| **Scorecard** | Each quote is checked against the transcript in code; every score can be overridden; a feedback letter is drafted if you want one |
| **Integrity** | Phones and other objects, second person, second voice, looking away, liveness hint, phone as second camera, screen sharing, live warnings, hash-chained log, adjustments for candidates who need them. No emotion analysis |
| **Models** | Bring your own key: Google, OpenAI, Anthropic, Mistral, Groq, xAI, DeepSeek, OpenRouter. Voice needs Google or OpenAI |
| **Connections** | Greenhouse, Lever and Ashby, documented API, signed webhooks |
| **Control** | Roles, audit log, daily limit of interview minutes, retention and erasure |

**Not there yet:** paid plans and signing in with Google, Microsoft or Facebook are shown as "coming soon". There is no two-step sign-in. Comparing a
face with an identity document is switched off, because its model is not maintained any more. The container files and the connections to Greenhouse,
Lever and Ashby have not been run against the real thing.

## Start it

You need Python 3.12 or 3.13, Node 22, PostgreSQL 15+, Java 17+ and Liquibase 5. First-time setup, step by step:
[docs/OPERATIONS.md](docs/OPERATIONS.md#run-it-on-your-own-machine). After that, three terminals:

```bash
cd backend  && daphne -b 127.0.0.1 -p 8000 config.asgi:application              # 1. the server
cd backend  && python manage.py procrastinate worker --delete-jobs successful   # 2. the worker: without it nothing is scored
cd frontend && npm run dev                                                      # 3. the web app: http://localhost:5173
```

Open http://localhost:5173, create an account, choose "Hiring team" or "Student", and add an AI key.

## Manage it

### In the app

| I want to | Where |
|---|---|
| Add or change an AI key, choose which model does what, limit the minutes per day | Settings, "AI keys and models" |
| Add a colleague or change a role | Settings, "People". **Owner:** everything. **Recruiter:** jobs, invitations, results. **Reviewer:** reads interviews and records decisions |
| Choose how strict the checks are | Job, "Interview rules": lenient never ends an interview, standard ends it after three clear violations, strict after two |
| Move, renew or withdraw an invitation | Job, "Candidates" |
| Decide how long interviews are kept | Settings, "Organisation" |
| Delete everything about one person | The candidate's profile, or "Erase this interview" |
| Connect other software | Settings, "Connect your own systems", and the guide for developers in the app |
| See who did what | Settings, "Who did what" |

### On the server

| I want to | How |
|---|---|
| Put it on the internet from this computer, for free | `python deploy/publish.py`. It prints the address, which **changes at every start**. The site is online as long as that window is open and the computer is awake |
| See whether it is well | `/api/health/ready/` answers 200. Logs of a published site: `%LOCALAPPDATA%/ai-voice-interview/publish/logs` |
| Update to a newer version | `git pull`, `pip install -r requirements.txt`, `python manage.py liquibase update`, `npm install`, then start again |
| Back up and restore | `publish.py` saves the database and files every hour. [How to restore](docs/OPERATIONS.md#back-up-and-restore) |
| Send e-mails (invitations, password reset) | Set `EMAIL_HOST` in `backend/.env`. Without it you copy the links yourself, and forgotten passwords cannot be reset |
| Change a secret, watch numbers, use containers | [docs/OPERATIONS.md](docs/OPERATIONS.md) |

## What things are called

| Name | Meaning |
|---|---|
| **AI Voice Interview** | The product. The repository is `AI-Voice-Interview-System` |
| **Space** | A hiring team or a student's practice area. Each has its own data and its own AI key |
| **Job** | A position with its description, scored points, questions and rules |
| **Scored point** | One thing to score, with a weight and a description of weak, solid and outstanding |
| **Invitation** | A personal link for one candidate and one job |
| **Interview** | One conversation: recording, transcript, code, scorecard, integrity check |
| **Scorecard** | Scores from 1 to 5 with quotes, drafted by AI, until a person sets their own |
| **Integrity check** | Observations during the interview. Hints for a person, never proof |
| **Practice round** | A student's interview. Only the student sees it |

## Documentation

| Document | For |
|---|---|
| [Operations](docs/OPERATIONS.md) | Setting up, publishing, updating, watching, backing up |
| [Architecture](docs/ARCHITECTURE.md) | Design, estimates and trade-offs |
| [API](docs/API.md) | Connecting other software |
| [Compliance](docs/COMPLIANCE.md) | Personal data, model licences |
| [Framework research](docs/reports/Framework%20options%20and%20feature%20gaps.md) | What was compared, and why |

### Where the code is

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

## Before real candidates

* Attention and reading detectors are heuristics. Calibrate them on your own data and test for bias across skin tones, lighting, glasses
  and head coverings. Observations are for review, never proof.
* AI scoring of interviews is not validated against job performance. Keep the human decision, and get legal advice for your countries.
* Use paid keys: free tiers may train on what candidates say. Have the model licences reviewed ([Compliance](docs/COMPLIANCE.md)).
* Liquibase 5 is under the Functional Source License: free to use here, not open source in the OSI sense.
