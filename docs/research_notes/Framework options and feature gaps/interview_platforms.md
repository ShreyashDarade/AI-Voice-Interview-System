# Commercial AI interview platforms: features and gaps (as of 25 Dec 2026)

## What do the vendors offer, and which are still operating?

### Takeaway
The leading products are all built around one loop: job description, then AI-drafted and human-approved questions and rubric, then invite link, then adaptive AI interview, then an evidence-linked scorecard, then human decision, then ATS write-back. Recent consolidation: BrightHire was bought by Zoom, Ribbon has agreed to be bought by Dayforce, and Apriora is now Alex.

### Cited Findings

Everything below is a **vendor claim** unless marked "secondary". None was independently tested.

#### Feature matrix
Y = claimed in a source read for these notes. P = partial or secondary source only. `?` = not found (not proof of absence).

| Vendor | Job-based setup / question gen | Rubric scorecard | Evidence tied to score | Invite / scheduling | Recording | Languages | Coding | Integrity / fraud | ATS / API | Candidate feedback | Bias audit claim |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HireVue | Y | Y | Y | P | Y | Y | P (separate assessments) | P | Y | P | Y |
| BrightHire Screen | Y | Y | Y | P | Y | P | ? | ? | Y | ? | Y |
| Ribbon | P | Y | ? | Y | Y | Y (10) | ? | Y | Y (60+, API, MCP) | ? | Y |
| Alex (ex-Apriora) | P | Y | ? | Y | P | Y (30) | ? | Y (+ ID check) | Y (33+) | ? | P (secondary) |
| micro1 | Y | P | P | Y | P | Y (36 codes) | Y | Y | API | ? | ? |
| Talview Ivy | P | P | ? | ? | ? | ? | ? | Y (partly separate SKUs) | P | ? | ? |
| HackerEarth OnScreen | P | P | ? | ? | P | P | Y | Y (ID) | P | ? | ? |
| HackerRank Chakra | P | P | Y (detailed findings) | ? | Y | ? | Y | Y | P (Greenhouse, Ashby) | ? | ? |
| Sapia (text chat) | Y | Y | Y | Y | n/a (text) | Y | ? | ? | Y | Y | Y |
| Metaview | Y | Y | Y (quotes) | ? | Y | ? | ? | ? | Y | ? | ? |
| Humanly | P | P | ? | P | P | ? | ? | ? | P | ? | ? |
| Mercor | P | ? | ? | P (retakes) | P | ? | ? | P | ? | ? | ? |
| Karat (human-led) | Y | Y | ? | ? | ? | ? | Y (IDE + AI assistant) | Y (external AI banned) | ? | ? | ? |

#### Per vendor
- **HireVue**: AI suggests questions and rubrics from the job description; employer approves; two-way voice with follow-ups; "Meets / Does Not Meet" qualification checks; custom 1–5 or validated competencies with behavioural anchors; answers candidate questions; consent, accommodations, non-AI path; script locks, version history, audit logs; branding; scores shown in the ATS — [HireVue product page](https://www.hirevue.com/platform/ai-interviewer)
- HireVue AI Interviewer launched June 2026; HireVue acquired Hireguide technology in March 2026 (secondary summary of the launch) — [HireVue press release](https://www.hirevue.com/press-release/hirevue-launches-ai-interviewer)
- HireVue languages: English, Spanish, French, Portuguese; CEFR-aligned language score in the candidate profile — [HireVue blog](https://www.hirevue.com/blog/hiring/ai-interviewer-software-enterprise-hiring)
- **BrightHire Screen**: async two-way voice/video screens; team-defined tiered rubric; per-criterion levels from transcript evidence; role weights; composite score; advance / manual-review / decline thresholds; transcript and recording in the ATS; decision log — [BrightHire](https://brighthire.com/blog/how-ai-interviewers-evaluate-and-score-candidates/)
- BrightHire also does live-interview notes and ATS scorecard auto-fill; owned by Zoom (announced Nov 2025, closed Dec 2025; secondary) — [comparison article](https://www.socialtalent.com/compare/metaview-vs-brighthire), [SEC filing](https://www.sec.gov/Archives/edgar/data/1585521/000158552126000030/R14.htm)
- **Ribbon**: adaptive voice interviews on any phone, 10 languages; custom rubrics, ranked summaries; 24/7 self-scheduling; SMS/email/WhatsApp outreach and reminders; two-way ATS sync with 60+ systems; SSO; API with OpenAPI spec and MCP server; analytics; off-screen and response-timing flags; NYC LL144 audit (2025). Its page conflicts with itself on SOC 2 Type I vs Type II — [Ribbon](https://www.ribbon.ai/)
- Ribbon has signed an agreement to be acquired by Dayforce — [Ribbon](https://www.ribbon.ai/)
- Ribbon pricing: $499/mo for 100 interviews, $999/400, $1,999/1,000, annual billing (secondary) — [recruitingtechreviews](https://recruitingtechreviews.com/articles/ribbon-review)
- **Alex**: video, phone, SMS, WhatsApp; 30 languages; resume screening; fraud scoring of applications (Verify); live interview flagging (Proctor); government ID vs selfie (Identity); calendar booking (Coordinator); ATS talent rediscovery; 33+ ATS integrations. No bias audit mentioned on the home page — [Alex](https://www.alex.com/)
- A third-party page says Alex is audited monthly by Warden AI (secondary, unconfirmed) — [withai.top](https://withai.top/tool/alex)
- **micro1**: API creates an interview with up to 10 skills, up to 20 timed custom questions (audio or text), 36 interview language codes, candidate language switching, coding round in 13 named languages or candidate's choice, proctoring on by default — [micro1 API reference](https://ai-recruiter.micro1.ai/api-reference/interview/create-a-new-interview)
- micro1 recruiter reports reportedly include per-skill ratings with written feedback, timestamped transcript, video, proctoring score and violation list (secondary) — [HireAIScore](https://www.hireaiscore.com/vendors/micro1)
- micro1 is operating, but the page at its AI-interviewer URL now describes AI training data, evaluation and robotics products, not the interviewer; the company's focus appears to have shifted — [micro1](https://www.micro1.ai/ai-interviewer)
- **Talview Ivy**: conversational AI interviewer; claims mid-session face authentication and synthetic-media detection — [Talview](https://www.talview.com/en/); SAP's partner page cites facial matching, voice authentication and behavioural signals — [SAP](https://www.sap.com/products/hcm/partners/talview-inc-ivy-interviewing-agent-and-alvy-proctoring-agent.html); a reviewer says identity and proctoring are separate products (secondary) — [Culturro](https://culturro.com/hr-software/ai-interview-agents/talview/)
- **HackerEarth OnScreen** (launched Apr 2026): avatar video technical screen, KYC/ID verification, live IDE, ATS (Workday, Greenhouse, Lever, Ashby) and API claimed. The product page could not be read; this comes from search summaries — [HackerEarth announcement](https://www.hackerearth.com/blog/introducing-hackerearth-onscreen-ai-powered-interviews-around-the-clock), [OnScreen page](https://www.hackerearth.com/ai/onscreen)
- **HackerRank Chakra** (GA early Oct 2026, secondary): report with overall and section scores, strengths, gaps, suspicious activity, areas to probe next round, playable recording; flags likely LLM-written answers; observation mode; coding and repository questions — [HackerRank Fall 2026](https://www.hackerrank.com/release/fall-2026); Greenhouse and Ashby integrations — [April 2026 release notes](https://support.hackerrank.com/articles/4368819843-april-2026-release-notes)
- **Sapia**: untimed text chat, five structured questions; job-analysis studio recommends competencies, employer confirms weights; CEFR communication rating; fit score, summary and evidence per item; personalised feedback to every candidate; interview scheduling; analytics; recruiter co-pilot; multilingual; no video, voice or face analysis; published independent bias audit — [Sapia](https://sapia.ai/platform/interview/)
- **Metaview**: scorecards pre-filled with verbatim quotes per competency; voice screening agent with a prose rubric and named bands per question and evidence by question; write-back to Greenhouse, Ashby, Lever, Workable — [Metaview blog](https://www.metaview.ai/resources/blog/candidate-scoring)
- **Humanly**: product list includes AI Recruiter, AI Interviewer, AI Notetaker, Talent CRM and ATS; the interviewer page fetched returned "not found" — [Humanly](https://www.humanly.io/ai-interviewer)
- **Mercor** (secondary only): about 20-minute on-camera AI screen, up to three retakes, result reusable across applications — [prachub guide](https://prachub.com/resources/mercor-ai-interview-guide-2026-20-minute-voice-screen-retakes-screen-sharing-and-score-reuse)
- **Karat NextGen** (Dec 2025): human interviewers, VS Code-style IDE with built-in AI assistant, external AI banned — [Karat](https://karat.com/karat-launches-nextgen-interviews-the-first-human-led-ai-enabled-talent-evaluation-solution/)

### Inferences
- All vendors checked appear to be operating; no shutdown was found. Ownership changes (Zoom, Dayforce) make those two more likely to become platform features than standalone tools.
- Voice AI interviewing is now a commodity. Differentiation is moving to rubric quality, evidence, fraud detection and integration depth.

### Gaps
- Mercor, Humanly and Talview features could not be confirmed from primary product docs.
- No pricing for HireVue, Alex, HackerEarth, BrightHire or Sapia was confirmed.
- Metaview's reported Aug 2026 acquisition of Reval and Sep 2026 funding came from unverified aggregators and are left out.

## Which features are table stakes versus differentiators?

### Takeaway
Table stakes: role setup with question and rubric generation, competency scorecards with evidence, invite links, recording and transcript review, a recruiter UI, several languages and ATS sync. Differentiators: coding, ID/deepfake fraud stack, candidate feedback, published bias audits and phone/SMS/WhatsApp channels. Our proctoring is already stronger than what many vendors describe.

### Cited Findings
- Job description to questions plus rubric with human approval: [HireVue](https://www.hirevue.com/platform/ai-interviewer), [Sapia](https://sapia.ai/platform/interview/), [BrightHire](https://brighthire.com/blog/how-ai-interviewers-evaluate-and-score-candidates/)
- Human-makes-the-decision positioning: [HireVue](https://www.hirevue.com/platform/ai-interviewer), [Ribbon](https://www.ribbon.ai/), [BrightHire](https://brighthire.com/blog/how-ai-interviewers-evaluate-and-score-candidates/), [Sapia](https://sapia.ai/platform/interview/)
- ATS sync as a headline feature: [Ribbon](https://www.ribbon.ai/), [Alex](https://www.alex.com/), [Metaview](https://www.metaview.ai/resources/blog/candidate-scoring)
- Multi-language: [Ribbon (10)](https://www.ribbon.ai/), [Alex (30)](https://www.alex.com/), [micro1 (36 codes)](https://ai-recruiter.micro1.ai/api-reference/interview/create-a-new-interview), [Sapia](https://sapia.ai/platform/interview/)

### Inferences

#### Top 10 gaps ranked by value versus effort
Effort: S = days, M = 1–3 weeks, L = a month or more (rough engineering judgement, not sourced). Implementation notes assume the existing Django 6.1 / DRF / Channels backend (`core.Resume`, `core.Interview` with an `evaluation` JSON field, `proctoring` tenants, sessions, events, evidence, webhooks) and the React/Vite frontend.

| # | Gap | Class | Value | Effort | Django + React implementation |
|---|---|---|---|---|---|
| 1 | Job/role definitions + competency rubric | Table stakes | Very high | M | Models `Job(tenant, title, description, status)`, `Competency(job, name, weight, anchors JSON 1–5)`, `RubricVersion` (immutable once an interview uses it); `Interview.job` + `rubric_version` FKs. DRF viewsets scoped by tenant. Feed competencies into the Gemini Live system prompt and merge with the resume probe plan. React job editor. |
| 2 | Evidence-linked scorecard with human override | Table stakes | Very high | M | `Scorecard` and `CompetencyScore(score, rationale, evidence[{turn_id, quote}], confidence, not_assessed)`. Store transcript turns as rows with timestamps. Schema-constrained LLM output; **server rejects any quote that is not a substring of the cited turn**. `HumanReview(reviewer, override, reason, decision)` kept separate from AI scores; no automatic reject. |
| 3 | Candidate invites (single-use link, expiry, reminders, reschedule) | Table stakes | Very high | S | `Invite(job, email, token_hash, expires_at, opened_at, status)`; reuse the signing pattern in `proctoring/framework/tokens.py`; Django email backend; reminder management command run by cron; webhook events `invite.*`. React landing page with device check. Calendar booking is not needed for on-demand interviews. |
| 4 | Candidate disclosure, consent, accommodation / non-AI path, decision audit | Legal requirement in places | High | S | Extend existing `consent_at`/`consent_version`/`accommodations`: versioned notice text per tenant, "you are talking to an AI" line spoken and shown, "request alternative process" action, append-only decision log (the existing hash chain in `framework/audit.py` can be reused), per-candidate explanation export. |
| 5 | AI-drafted questions + question bank | Table stakes | High | S–M | `Question(competency, text, follow_ups, approved_by, version)`; endpoint drafts from job description; nothing is asked until approved; snapshot the question set on each `Interview`. |
| 6 | Recruiter dashboard | Table stakes | Very high | M | React routes: jobs, candidate pipeline, review page (scorecard, transcript with quote jump, proctor timeline, evidence stills), compare. Needs real user accounts and roles (Django auth + `TenantMembership`), since API keys must not live in the browser. |
| 7 | Multi-language interviews | Table stakes | High | S | `Job.languages`, `Invite.language`; pass language to the Gemini Live session and prompt; score in the source language and keep original-language quotes. Verify each language live and check the model's supported list first. |
| 8 | Recording and timestamped playback | Table stakes | High | M | Capture both audio streams in the Channels consumer (or `MediaRecorder` chunks), store via `FileField`/object storage with a retention date consistent with `proctor_purge`; signed, expiring URLs; React player synced to transcript turns. Audio first, video later. |
| 9 | Analytics + adverse-impact export | Analytics common; audit a differentiator and needed for NYC | High | M | Funnel and score aggregates by job via ORM. Optional, voluntary demographic data in a **separate table** never visible to reviewers or the LLM; command computing selection/scoring rates and impact ratios per sex, race/ethnicity and intersection. |
| 10 | ATS connector (start with one) | Table stakes | High | L | `ATSConnection` (encrypted credentials), `ExternalRef`; adapter interface; inbound job/candidate webhooks, outbound scorecard note on review. Start with Greenhouse (Harvest v3) or Ashby; reuse `WebhookDelivery` retry logic. |

#### Next tier
- **Candidate feedback** (S–M; differentiator, [Sapia](https://sapia.ai/platform/interview/)): a separate, human-approved, strengths-and-development note with no score or hiring verdict.
- **Coding exercises** (L; only for technical hiring): Monaco editor plus an isolated sandbox runner; never execute candidate code in the Django process.
- **AI-generated-answer and response-latency flags** (M; [Ribbon](https://www.ribbon.ai/), [HackerRank](https://www.hackerrank.com/release/fall-2026)): advisory signals only, because no independent accuracy evidence was found.
- **Phone / WhatsApp channels** (L): [Alex](https://www.alex.com/), [Ribbon](https://www.ribbon.ai/).

#### Do not build
- Emotion, sentiment-from-voice/face or "body language" scoring. EU guidance treats emotion recognition in recruitment as prohibited (see next section). Some vendors claim non-verbal analysis; do not copy it.

### Gaps
- "Table stakes" is judged from about a dozen vendors with uneven documentation, not from a market census.
- No independent data on which features buyers weigh most.

## How do they do structured scoring, rubrics, evidence and bias/explainability disclosure?

### Takeaway
The common pattern is a pre-approved rubric with behavioural anchors, per-criterion scores tied to transcript evidence, role weights, and a human decision. Legally: NYC requires an annual independent bias audit, publication and notice; the EU AI Act's high-risk duties for hiring now apply from 2 December 2027, while the emotion-recognition ban is already in force.

### Cited Findings

#### Scoring practice (vendor claims)
- HireVue: behaviourally anchored scales tied to interview evidence and the rubric, with the reason a criterion was met or not — [product page](https://www.hirevue.com/platform/ai-interviewer)
- HireVue explainability statement: five anchor levels from novice to expert, models trained on expert human ratings, opted-out candidates rated manually on the same scales — [2025 explainability statement](https://www.hirevue.com/wp-content/uploads/2026/01/HV_2025_AI_Short-Form_Explainability-Statement-1.pdf)
- HireVue testing claims: four-fifths rule, Z-test and selection-rate ratio before models go live, annual independent audits, per-customer monitoring; cites NYLL144, EEOC, NIST AI RMF, EU AI Act, ISO 42001 — [product page](https://www.hirevue.com/platform/ai-interviewer)
- BrightHire: rubric levels defined before interviews; scores against benchmarks, not other candidates; thresholds route to manual review; each recommendation logged with timestamp, inputs and outputs; annual third-party bias audits — [BrightHire](https://brighthire.com/blog/how-ai-interviewers-evaluate-and-score-candidates/)
- Metaview: every rating linked to the candidate's verbatim words; the interviewer confirms it — [Metaview](https://www.metaview.ai/resources/blog/candidate-scoring)
- Sapia: each score traceable to the candidate's answers; same questions and criteria for all; bias audit published — [Sapia](https://sapia.ai/platform/interview/)

#### NYC Local Law 144
- A bias audit must be no more than one year old at time of use; a summary must be public; notice to candidates or employees 10 business days before use — [NYC DCWP](https://www.nyc.gov/site/dca/about/automated-employment-decision-tools.page)
- Impact ratios are computed on selection rates, or, for scoring tools, scoring rates (share above the sample median), by sex, race/ethnicity and intersectional categories; categories under 2% may be excluded with justification; the summary must publish counts, rates, ratios, data source and number of unknowns — [DCWP final rule](https://www.sidley.com/-/media/resource-pages/ai-monitor/laws-and-regulations/20230406-nyc-dcwp-notice-of-adoption-of-final-rule-for-local-law-144.pdf?la=en)

#### EU AI Act
- High-risk (Annex III, including employment) obligations moved from 2 Aug 2026 to 2 Dec 2027 by the Digital Omnibus, reported as Regulation (EU) 2026/1744 — [DLA Piper](https://knowledge.dlapiper.com/dlapiperknowledge/globalemploymentlatestdevelopments/2026/The-Digital-AI-Omnibus-Proposed-deferral-of-high-risk-AI-obligations-under-the-AI-Act), [Obligara](https://obligara.com/news/2026-11-13-eu-ai-act-digital-omnibus-delay)
- Deployer duties: competent human oversight, representative input data, monitoring and incident reporting, keep logs at least six months, inform workers' representatives and affected persons, support DPIA — [Article 26](https://artificialintelligenceact.eu/article/26/)
- People must be told they are interacting with an AI system, unless obvious; listed as applying from 2 Aug 2026 — [Article 50](https://artificialintelligenceact.eu/article/50/)
- Right to "clear and meaningful explanations of the role of the AI system" in decisions with significant adverse effect — [Article 86](https://artificialintelligenceact.eu/article/86/)
- Commission guidelines (Feb 2025, non-binding) treat emotion recognition from biometric data during recruitment as within the Article 5(1)(f) prohibition, covering employers as deployers — [Wolters Kluwer](https://legalblogs.wolterskluwer.com/global-workplace-law-and-policy/the-prohibition-of-ai-emotion-recognition-technologies-in-the-workplace-under-the-ai-act/), [CMS](https://cms.law/en/gbr/legal-updates/eu-commission-issues-guidelines-on-prohibited-ai-practices-part-ii)

#### US states
- Colorado SB26-189 (replaces the 2024 AI Act): clear notice at point of interaction; within 30 days of an adverse decision, a plain-language description of the automated tool's role; data access and correction; meaningful human review on request; records for at least 3 years; developer duties from 1 Jan 2027, Attorney General rules due by then — [Colorado General Assembly](https://leg.colorado.gov/bills/SB26-189)
- Secondary sources give 1 Jan 2027 as the effective date for the law generally — [Venable](https://www.venable.com/insights/publications/2026/07/colorados-new-ai-law-what-employers-need-to)
- Illinois HB 3773 took effect 1 Jan 2026 (bars discriminatory AI effects and zip-code proxies; notice required), and the AI Video Interview Act has applied since 2020 (secondary; sources disagree on the status of the notice rules) — [meilynx](https://www.meilynx.com/reference/employment-ai-laws), [simplehire](https://simplehire.ai/blog/ai-hiring-laws-2026)

### Inferences
- A single design covers most of this: versioned rubric, quote-verified evidence, separate human decision record, candidate notice and consent, per-candidate explanation export, review request, 3-year decision-record retention (configurable, separate from biometric purge), and impact-ratio export.
- Our webcam gaze/face/identity processing is biometric processing. It should stay limited to integrity, never feed competency scores, and never infer emotion. It should be reviewed by counsel (GDPR and Illinois biometric law were not researched).
- "Human review required" already in our summary step is a good base, but it needs a recorded reviewer, decision and reason to demonstrate oversight.

### Gaps
- NYC civil penalty amounts were not confirmed from a source read here.
- Article 50 and 86 dates come from an unofficial consolidated site; whether the Omnibus changed their effect for Annex III systems was not verified against the Official Journal. Article 86 applies to high-risk systems, so it may have no practical effect until Dec 2027.
- Vendor bias-audit reports themselves were not opened, so audit results are unverified.
- This is product research, not legal advice.
