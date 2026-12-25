import { useState } from 'react'
import { Link } from 'react-router'
import { useTitle } from '../ui'
import { Code, Facts, Guide, type Part } from '../ui/Guide'

type Lang = 'curl' | 'python'
const here = window.location.origin

const EXAMPLES: Record<string, { name: string; curl: string; python: string }> = {
  jobs: {
    name: 'List your open jobs',
    curl: `curl "${here}/api/jobs/?status=open" \\
  -H "Authorization: Bearer $INTERVIEW_KEY"`,
    python: `import os, requests

api = requests.Session()
api.headers["Authorization"] = "Bearer " + os.environ["INTERVIEW_KEY"]

answer = api.get("${here}/api/jobs/", params={"status": "open"})
answer.raise_for_status()       # stops here if the key is wrong
for job in answer.json()["results"]:
    print(job["id"], job["title"])`,
  },
  invite: {
    name: 'Invite a candidate',
    curl: `curl -X POST "${here}/api/invites/" \\
  -H "Authorization: Bearer $INTERVIEW_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "job": "JOB_ID",
    "candidate_name": "Ravi Kumar",
    "candidate_email": "ravi@example.com",
    "external_ref": "applicant-1042"
  }'`,
    python: `answer = api.post("${here}/api/invites/", json={
    "job": "JOB_ID",
    "candidate_name": "Ravi Kumar",
    "candidate_email": "ravi@example.com",
    "external_ref": "applicant-1042",
})
answer.raise_for_status()
print(answer.json()["url"])   # send this link to the candidate`,
  },
  time: {
    name: 'Invite for a fixed time',
    curl: `curl -X POST "${here}/api/invites/" \\
  -H "Authorization: Bearer $INTERVIEW_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "job": "JOB_ID",
    "candidate_name": "Ravi Kumar",
    "candidate_email": "ravi@example.com",
    "starts_at": "START_TIME",
    "timezone": "Asia/Kolkata",
    "late_minutes": 15
  }'`,
    python: `answer = api.post("${here}/api/invites/", json={
    "job": "JOB_ID",
    "candidate_name": "Ravi Kumar",
    "candidate_email": "ravi@example.com",
    "starts_at": "START_TIME",
    "timezone": "Asia/Kolkata",
    "late_minutes": 15,
})
answer.raise_for_status()
print(answer.json()["url"])`,
  },
  result: {
    name: 'Read one result',
    curl: `curl "${here}/api/interviews/INTERVIEW_ID/" \\
  -H "Authorization: Bearer $INTERVIEW_KEY"`,
    python: `answer = api.get("${here}/api/interviews/INTERVIEW_ID/")
answer.raise_for_status()
result = answer.json()
print(result["candidate_name"], result["status"], result["overall"])
if result["scorecard"]:
    for s in result["scorecard"]["scores"]:
        print(s["competency"], s["score"], s["rationale"])`,
  },
  list: {
    name: 'List interviews nobody has decided on, best score first',
    curl: `curl "${here}/api/interviews/?decision=none&order=score" \\
  -H "Authorization: Bearer $INTERVIEW_KEY"`,
    python: `answer = api.get("${here}/api/interviews/", params={"decision": "none", "order": "score"})
answer.raise_for_status()
for i in answer.json()["results"]:
    print(i["overall"], i["candidate_name"], i["external_ref"])`,
  },
}

const RECEIVER = `# pip install flask standardwebhooks
import os
from flask import Flask, request
from standardwebhooks.webhooks import Webhook, WebhookVerificationError

app = Flask(__name__)
secret = Webhook(os.environ["SIGNING_SECRET"])      # from Settings

@app.post("/interview-events")
def receive():
    try:
        event = secret.verify(request.get_data(), dict(request.headers))
    except WebhookVerificationError:
        return "", 400                              # not sent by us
    if event["type"] == "interview.scored":
        print(event["data"]["external_ref"], event["data"]["overall"])
    return "", 204`

function Example({ of, lang }: { of: keyof typeof EXAMPLES; lang: Lang }) {
  const e = EXAMPLES[of]!
  return <Code name={`${e.name}, ${lang === 'curl' ? 'command line' : 'Python'}`}>{e[lang]}</Code>
}

const parts = (lang: Lang): Part[] => [
  { id: 'uses', title: 'What people use it for', body: <>
    <Facts head={['You want to', 'How']} rows={[
      ['Invite applicants automatically, for example when they reach the interview stage in your hiring system', 'Create an invite and send the link it returns.'],
      ['Book an interview for a set time', 'Create an invite with a start time. The candidate can add it to a calendar.'],
      ['Show the score in your own system', 'Receive the “interview.scored” event, then read the result.'],
      ['Tell your team in a chat when a result is ready', 'Receive the same event and post a message.'],
      ['Build a weekly report', 'List the finished interviews and save what you need.'],
    ]} />
    <p>If you use Greenhouse, Lever or Ashby, you do not need any of this: connect them under <Link to="/app/settings">Settings</Link>.</p>
  </> },
  { id: 'start', title: 'Get ready', body: <>
    <ol>
      <li>Create a job in the app, with its questions, and leave it open. Interviews also need an AI key under Settings.</li>
      <li>An owner opens <Link to="/app/settings">Settings</Link>, goes to “Connect your own systems” and presses “Replace it”. The new API key is shown once.</li>
      <li>Keep the key on your server, for example in the environment variable <code>INTERVIEW_KEY</code>. Never put it in a web page or an app: whoever has it can read your candidates’ results. If it leaks, replace it, and the old one stops working at once.</li>
      <li>Send it with every request as <code>Authorization: Bearer px_…</code></li>
    </ol>
    <Example of="jobs" lang={lang} />
    <p>Each job has an <code>id</code>. You need it to invite someone.</p>
  </> },
  { id: 'invite', title: 'Invite a candidate', body: <>
    <Example of="invite" lang={lang} />
    <p>The answer contains <code>url</code>, the candidate’s personal link. It is returned only this once. The candidate opens it, uploads a resume, agrees to the terms and starts; your software has nothing more to do.</p>
    <p><code>external_ref</code> is your own number for this person. It comes back with the result, so that you know who it belongs to.</p>
    <p>If your connection breaks before the answer arrives, you do not know whether the invitation exists. Send a text of your own, different for each invitation, as the header <code>Idempotency-Key</code>. Then you can simply repeat the request: you get the first answer again, and nobody is invited twice.</p>
    <h3>For a fixed time</h3>
    <Example of="time" lang={lang} />
    <p><code>starts_at</code> is a date and time with its offset, such as <code>2027-02-15T10:00:00+05:30</code>. The page opens 15 minutes earlier, and the candidate may be up to <code>late_minutes</code> late. To move it, send the new time to <code>/api/invites/INVITE_ID/reschedule/</code>. The link stays the same.</p>
  </> },
  { id: 'result', title: 'Read the result', body: <>
    <Example of="result" lang={lang} />
    <Facts head={['Field', 'What it tells you']} rows={[
      [<code>status</code>, 'pending, in_progress, completed, terminated (ended early) or expired (the candidate left)'],
      [<code>overall</code>, 'The drafted score from 1 to 5, empty until scoring has finished'],
      [<code>scorecard</code>, 'Scores per criterion with reasons and quotes, strengths, concerns, and which questions were answered'],
      [<code>turns</code>, 'The conversation, word by word, with times'],
      [<code>session.verdict</code>, 'clear, review or fail. “review” means: look at the pictures in the app before deciding'],
      [<code>decision</code>, 'advance, hold or decline, once a person has decided'],
    ]} />
    <p>Scores are drafts. Only a signed-in person can record a decision; the API cannot.</p>
    <Example of="list" lang={lang} />
    <p>Lists come in pages of 25. Follow <code>next</code>, or add <code>page_size</code> up to 100. You can also filter by <code>job</code>, <code>status</code> and <code>q</code> for a name.</p>
  </> },
  { id: 'events', title: 'Be told when a result is ready', body: <>
    <p>Enter the https address of your own server under <Link to="/app/settings">Settings</Link>. We send it a message when something happens, so you do not have to keep asking.</p>
    <Facts head={['Event', 'When']} rows={[
      [<code>interview.scored</code>, 'Scoring has finished. “status” is ready, insufficient (too little was said) or failed'],
      [<code>session.started</code>, 'The candidate has started'],
      [<code>session.flagged</code>, 'The camera checks noted something a person should look at'],
      [<code>session.completed</code>, 'The interview ended normally'],
      [<code>session.terminated</code>, 'It was ended early, by your team or by your rules'],
      [<code>session.expired</code>, 'The candidate left and did not come back'],
    ]} />
    <Code name="Receive events, Python">{RECEIVER}</Code>
    <p>Always check the signature as shown, because anyone can send a message to a public address. Answer within a few seconds with a status from 200 to 299. Otherwise we try again, up to 8 times over about a day. The same message can arrive twice; its <code>webhook-id</code> header is then the same. The button “Send a test event” in Settings sends one called <code>ping</code>.</p>
  </> },
  { id: 'errors', title: 'When a request fails', body: <>
    <p>Every error has a short code for your program and a sentence for people: <code>{'{"error": "invalid", "detail": "Enter a valid email address."}'}</code></p>
    <Facts head={['Status', 'What to do']} rows={[
      ['400 invalid', 'A value is missing or wrong. “fields” names it.'],
      ['401', 'The key is missing, mistyped or was replaced.'],
      ['403', 'The key may not do this, for example record a decision.'],
      ['404', 'It does not exist, or it belongs to another company.'],
      ['409', 'It does not fit the current state. Read “detail”.'],
      ['412', 'Something has to be set up first, such as the AI key.'],
      ['429', 'Too many requests. Wait for the number of seconds in the Retry-After header.'],
      ['500 or 503', 'A problem on our side. Try again after a short wait.'],
    ]} />
    <p>The limits are 600 requests a minute and 300 new invites an hour.</p>
  </> },
]

export default function Developers() {
  useTitle('Guide for developers')
  const [lang, setLang] = useState<Lang>('curl')
  return (
    <>
      <div className="page-head">
        <div className="stack-s"><h1>Guide for developers</h1><p className="muted">Let your own software invite candidates and collect results. Only people in your hiring team can see this page.</p></div>
        <fieldset className="choices choices--two" aria-label="Language of the examples">
          {([['curl', 'Command line'], ['python', 'Python']] as const).map(([k, l]) => <label key={k}><input type="radio" name="lang" checked={lang === k} onChange={() => setLang(k)} /><span>{l}</span></label>)}
        </fieldset>
      </div>
      <Guide label="On this page" parts={parts(lang)} />
    </>
  )
}
