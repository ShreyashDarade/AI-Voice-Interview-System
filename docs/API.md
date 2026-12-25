# API guide

For people who work on this code. Customers read the shorter guide inside the app (`/app/developers`, hiring teams only); candidates, students and
hiring teams read `/how-it-works`. Neither the server nor the website publishes a list of all endpoints.

**Authentication.** `Authorization: Bearer px_...` with the key from Settings, or from `manage.py create_tenant "Name" --google-key` for API-only use (it asks for the AI key).
**Errors** always look like `{"error": "<code>", "detail": "<text>", "fields": {...}}`. **Lists** are paged with `page` and `page_size`.

## Add an AI key first

`POST /api/organisation/ai/keys/` `{provider, api_key}` (owner, signed in) tries every candidate model with the key for up to a minute and returns
those that work. `GET /api/organisation/ai/` lists keys, usable models and the choice per task; `PATCH` it with `{voice, scoring, drafting}`
as `provider:model`, or with `{provider}` to move everything to one provider. Until then, drafting, inviting and interviewing answer `412 ai_key_required`.

## Invite a candidate

1. `POST /api/jobs/draft/` `{title, description, experience_level, duration_minutes, language}` returns a drafted rubric. Nothing is saved.
   `POST /api/jobs/draft-exercise/` `{title, description, language}` drafts a coding exercise.
2. `POST /api/jobs/` with the job, `competencies[]` and `questions[]` (a question may carry `exercise {prompt, function, starter, tests}`),
   `require_screen_share`, `require_id`, `require_side_camera`, `status: "open"`.
3. `POST /api/invites/` `{job, candidate_name, candidate_email, external_ref?, accommodations?, expires_in_days?}` returns `url`, once. For a
   fixed time add `{starts_at, late_minutes, timezone}`; `POST /api/invites/<id>/reschedule/` changes it and keeps the link.
4. Webhook `interview.scored` arrives; `GET /api/interviews/<id>/` has transcript, scorecard, recordings and decisions.

Send `Idempotency-Key: <your own unique text>` with `POST /api/invites/` and `POST /api/interviews/`. When no answer arrives, send the same request
again with the same key: you get the first answer (header `Idempotent-Replayed: true`) and nobody is invited twice. Keys are kept for a day; the same
key with a different request is answered with 422 `key_reused`.

`PATCH /api/jobs/<id>/` may carry the `updated_at` you have read. When somebody else saved in between, the answer is 409 `changed_meanwhile`.

An invite's `begun` is false until the interview really starts. Until then it can be renewed, moved and revoked, also after the candidate agreed.
`email_status` is `queued`, `sent`, `failed`, or empty when no letter goes out (none was asked for, or enough were sent already).

`DELETE /api/interviews/<id>/erase/`, `DELETE /api/invites/<id>/` (never started), `DELETE /api/resumes/<id>/` (never used) and `DELETE /api/candidates/profile/?email=` (one person, everywhere) erase for good.
Ending an interview (`POST /api/interviews/<id>/end/`) keeps the verdict that was reached until then; it never becomes `fail` because you ended it.

`GET /api/interviews/` filters by `status`, `job`, `decision` (`none`, `advance`, `hold`, `decline`), `verdict`, `q`; `order=score`.
Decisions can only be recorded by a signed-in person.

## Use your own candidate page

`POST /api/resumes/` (multipart `file`) returns the resume `id`. `POST /api/interviews/` `{resume, job?, candidate_name, language?, policy?, policy_overrides?, accommodations?}` returns `session_id`,
`candidate_token` (4 hours), `telemetry_key`, `frame_rate_hz`, `max_frame_bytes`, `ws_path` and `voice_ws_path`.
`policy_overrides` are checked: unknown names, wrong types and values out of range are answered with 400 `invalid_policy`.

With the candidate token: `POST /api/proctor/sessions/<id>/consent/` `{accepted: true}`, optional `/preflight/` (multipart `frame`),
with `require_id` also `/id-check/` (multipart JPEGs `document` and `face`),
`/start/`, then the voice socket. `/side-camera/` returns the link to open on the phone. `frontend/src/candidate/connection.ts` is a complete client.

### Sockets

`/ws/proctor/<session_id>/` checks the camera (or proctors an interview held elsewhere). `/ws/interview/<interview_id>/` is the interview.
Offer the subprotocols `proctor.v2` and the candidate token. The `Origin` header must be an allowed origin.

| To the server | |
|---|---|
| binary `0x01` + PCM16 mono 16 kHz | microphone, about 100 ms each, sent all the time (silence included) |
| binary `0x02` + `!Id` (uint32 number, float64 seconds) + JPEG | camera frame at `frame_rate_hz` |
| binary `0x03` + JPEG | screen still, every few seconds |
| `{"type":"heartbeat"}` | every 5 s |
| `{"type":"events","seq","payload","sig"}` | `payload` is a JSON array of `{kind, ts, data}` as a string; `sig` = base64url HMAC-SHA256 with `telemetry_key` over `<session_id>:<seq>:<payload>`; start at `next_telemetry_seq` from `ready` |
| `{"type":"code","question","language","code","results":{"passed","total","output"},"final"}` | a run (`final: false`) or the submission of a coding exercise |
| `{"type":"complete"}` | the candidate ends the interview |

Event kinds: `visibility{hidden}` `focus{focused}` `fullscreen{active}` `clipboard{action,length}` `contextmenu` `devtools{open}`
`displays{count,extended}` `camera{event,label}` `shortcut{combo}` `env{webdriver,display_count}` `screen{state,surface}`.

From the server: binary is 24 kHz PCM16 to play. JSON: `ready`, `status`, `voice`, `speech`, `transcript{speaker,text,final}`,
`exercise{question,prompt,function,starter,tests}` (open the editor), `side_camera{on}`, `interrupted` (drop audio not played yet), `notice{kind,message,level,times,pictured}` (show it to the candidate), `completed`, `terminated`, `error`.

| Close code | Meaning | Client should |
|---|---|---|
| 1000 | finished | stop |
| 4001 | token invalid or expired | get new credentials |
| 4002 | voice model unavailable | reconnect with backoff; the interview waits half an hour and gets the time back |
| 4003 | ended by policy or the hiring team | stop |
| 4004, 4010 | unknown or already ended | stop |
| 4009 | opened somewhere else | stop |
| 4012 | not started yet | call `/start/` first |
| 4429 | server full | try again every few seconds; a started interview waits half an hour and gets the time back |
| other | connection lost | reconnect within 90 s. Opening the candidate's link again gives three minutes more, at most a quarter of an hour in all |

## Read integrity results

`GET /api/proctor/sessions/<id>/report/`: verdict, coverage, timeline, evidence and whether the event log is intact.
`/events/?after=<seq>` pages through the log; `/evidence/<id>/` returns a still. Verdicts are `clear`, `review` and `fail` (ended by policy).

Policies `lenient`, `standard` and `strict` can be adjusted per session with `policy_overrides`; `GET /api/proctor/policies/` shows every value.

## Practice accounts

Created with `POST /api/organisations/` `{name, kind: "practice"}`. `POST /api/practice/` `{role, description?, experience_level, language,
duration_minutes, coding}` writes the questions and returns `url`. It uses the newest file from `POST /api/resumes/` and answers `412 resume_required` without one; `GET` lists earlier rounds. `POST /api/practice/<id>/` returns a link
to continue, or with `{again: true}` a new round with the same questions. Results come from `/api/interviews/<id>/`, advice in `scorecard.coaching`.

## Candidates over all their interviews

`GET /api/candidates/?q=` lists people by e-mail address, `GET /api/candidates/profile/?email=` gives one person's interviews, answers, warnings and
resume. `POST /api/interviews/<id>/feedback-letter/` drafts a letter for the candidate; nothing is sent.

## Fairness and applicant tracking systems

`GET /api/analytics/fairness/` gives selection rates and impact ratios per group; groups under 5 decided candidates are withheld. Only interviews
held to the end count, and the figures change at most once a week.
`/api/integrations/` connects Greenhouse, Lever and Ashby: `PUT` a connection, link jobs under `job-links/`, `preview/` and `import/` candidates,
and `candidates/<id>/push/` the result.

## Webhooks

Events: `session.created`, `session.started`, `session.flagged`, `session.completed`, `session.terminated`, `session.expired`,
`interview.scored` (with your `external_ref`), `ping`. Signed in the [Standard Webhooks](https://www.standardwebhooks.com) format; deduplicate by `webhook-id`.

```python
from standardwebhooks.webhooks import Webhook
event = Webhook(signing_secret).verify(raw_body, request.headers)      # raises when forged or older than 5 minutes
```

Targets must be public `https` addresses. Failed deliveries are retried 8 times over about a day.
