# `resume` - offline resume understanding engine

A Python library (no Django import, no network, no LLM, no spaCy/NLTK/torch, no model downloads) that turns a
resume (PDF, DOCX, ODT, RTF, TXT, Markdown, HTML, LaTeX source, PNG, JPG) into structured data **plus** integrity signals and a deterministic interview *probe plan*.
Same input -> same output, always.

```python
from resume import parse_resume, ResumeParseError, UnsupportedFormat, MaliciousFile, ParseTimeout

result = parse_resume(path_or_bytes, filename=None, *, time_budget_s=20.0, ocr=True, default_region="US")
result.to_dict()                         # fully JSON-serialisable, schema_version "1.0"
result.integrity.flags                   # neutral review signals
result.probe_plan.to_prompt_context()    # injection-safe text for a voice interviewer's system prompt
```

## Pipeline

```
 bytes / path
     |
     v
 validate.py   content sniffing (see Formats; .doc/GIF/binary -> UnsupportedFormat)
     |         size / page / zip-bomb limits, PDF active-content scan (never executes anything)
     v
 extract.py    PDF : pdf.py (PDFium: styled text runs, hidden-text filter, rules, links) -> column detection ->
     |                row merge -> header/footer removal -> bullet normalisation -> wrapped-line reflow +
     |                de-hyphenation (+ optional OCR for scanned pages)  => List[Line(font, bold, bbox, page ...)]
     |         DOCX: raw OOXML walk (body, tables, text boxes, headers/footers, hyperlinks, list styles, vanish/white runs)
     |         TXT : encoding sniff, rules/underlines, indentation reflow
     |         ODT odt.py | RTF rtf.py | HTML, Markdown web.py | LaTeX latex.py  (markup -> lines via blocks.py)
     |         PNG/JPG and scanned PDF pages: ocr.py (Tesseract word boxes -> same column ordering as PDF)
     v
 privacy.py    drop DOB / gender / marital / nationality / religion / family / ID / photo   (-> redacted_fields)
     |
     v
 sections.py   heading lexicon + fuzzy (>=90) + formatting cues  => ordered Sections with line ranges
     |
     +--> contact.py     name (font size, heuristics, e-mail/linkedin fallback), e-mails, E.164 phones, location, links
     +--> skills.py      one trie-regex over data/skills.json (~976 skills) + context rules for ambiguous terms
     +--> experience.py  date ranges (dates.py) anchor entries; title/company/location from lexicons + separators
     +--> education.py   degree cues anchor entries; field / institution / years / GPA
     +--> extras.py      summary, projects, certifications, spoken languages
     v
 pipeline.py   interval-union total experience, per-skill months and last use, tenure, gaps, management
     |         months, seniority, confidences, warnings
     |
     +--> integrity.py   flags + risk score + SimHash fingerprint
     +--> plan.py        probe topics, verification claims, prompt context
     v
 ParsedResume (models.py)
```

Every sub-stage is wrapped: an unexpected exception becomes a `stage_failed:<stage>` warning (and a log record with
the exception type, never resume text) and the rest of the result is still returned. Only file-level problems raise.
A cooperative `Deadline` is checked between stages and pages.

## Formats

The type comes from the content; the extension only settles weak plain-text cases, and a mismatch is an
`extension_mismatch` info flag. The lists are exported as `resume.SUPPORTED_EXTENSIONS` / `SUPPORTED_MIME_TYPES`.

| extensions | MIME types | how it is recognised | read |
|---|---|---|---|
| `.pdf` | `application/pdf` | `%PDF-` | PDFium; OCR for scanned pages |
| `.docx` | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` | zip with `word/document.xml` | XML walk |
| `.odt` | `application/vnd.oasis.opendocument.text` | zip with that `mimetype` member | XML walk, headers, frames, tables |
| `.rtf` | `application/rtf`, `text/rtf` | `{\rtf` | own reader: bold, size, bullets, tabs, hidden runs, links |
| `.tex` `.latex` | `application/x-tex`, `application/x-latex`, `text/x-tex` | `\documentclass`, `\begin{document}` or resume macros | read as data (below) |
| `.html` `.htm` | `text/html` | doctype / tags | stdlib parser; CSS-hidden text removed |
| `.md` `.markdown` | `text/markdown`, `text/x-markdown` | extension, or `#` headings | headings, lists, tables, links, front matter |
| `.txt` `.text` | `text/plain` | anything else that decodes | encoding sniff |
| `.png` `.jpg` `.jpeg` | `image/png`, `image/jpeg` | magic bytes | Tesseract OCR |

Legacy `.doc` raises `UnsupportedFormat` ("save it as DOCX or PDF"); a password-protected Word file raises `EncryptedFile`.

**LaTeX is never compiled and no file or path is ever followed** (`\input`, `\include`, `\write`... are dropped).
Expanded: moderncv (`\name \cventry \cvitem \cvdoubleitem \social`...), "Jake's resume" / sb2nov
(`\resumeSubheading \resumeItem \resumeProjectHeading`), AltaCV (`\cvevent \cvtag \personalinfo`),
awesome-cv (`\cventry \cvskill \cvhonor`), res.cls, article `\section*`/itemize/tabular, `\href`, accents, and
zero-argument `\newcommand` text shortcuts. Unknown macros keep the text of their arguments. A resume split over
several `.tex` files only yields what is in the uploaded one.

## Public API

| name | purpose |
|---|---|
| `parse_resume(path_or_bytes, filename=None, *, time_budget_s=20, ocr=True, default_region="US", limits=None)` | parse in-process |
| `parse_resume_isolated(..., hard_timeout_s=30, max_memory_mb=3072, include_text=False)` | parse in a throw-away **spawned** process; returns the `to_dict()` result; kills the worker on timeout (`ParseTimeout`), maps a crashed worker to `ResumeParseError` |
| `ParsedResume.to_dict(include_text=False)` / `.redacted_text` / `.text` | serialisation, PII-masked text, cleaned text |
| `build_probe_plan(parsed, experience_level=None, n_topics=8)` | deterministic probe plan (also attached as `parsed.probe_plan`) |
| `ProbePlan.to_prompt_context(max_chars=1500)` | compact, injection-safe prompt block |
| `similarity(fp_a, fp_b)` | 0..1 SimHash similarity of two `integrity.fingerprint`s (also accepts hex / int / dict) |
| `redact_pii(text)`, `sanitize_for_prompt(text, max_len)` | log-safe masking / prompt-safe single-line text |
| `Limits(max_bytes=10MB, max_pages=20, hard_max_pages=200, max_zip_members=1000, ...)` | ingestion limits |
| `SCHEMA_VERSION = "1.0"` | |

Exceptions (all subclass `ResumeParseError(ValueError)`; single-argument constructors so they pickle):
`UnsupportedFormat`, `FileTooLarge`, `TooManyPages`, `EncryptedFile`, `MaliciousFile`, `EmptyResume`, `ParseTimeout`.

**Django integration notes** - suggested HTTP mapping: `UnsupportedFormat` 415, `FileTooLarge`/`TooManyPages` 413,
`EncryptedFile`/`MaliciousFile`/`EmptyResume`/other `ResumeParseError` 422, `ParseTimeout` 504. For uploads from
untrusted users call `parse_resume_isolated` from a worker/Celery task (spawn is safe inside Django: no inherited DB
connections; start-up and imports cost about 3 s per call, measured on a Windows development PC). `to_dict()` of a typical resume is 15-40 KB of JSON. Nothing is ever written to disk.
`core/resume_service.py` is the only caller in the Django project.

## Result schema (abridged)

```
schema_version, source{format,pages,bytes,sha256,text_sha256,extraction_method,ocr_used},
contact{name,name_confidence,email,emails[],phone,phones[{e164,raw,region}],location,links[{url,type,label}]},
summary,
skills[{name,category,aliases_matched[],evidence,mentions,first_seen_in,evidence_sources[],experience_months,months,last_used 'YYYY-MM'|null,implied,confidence}],
soft_skills[...same...],
experience[{title,company,location,start 'YYYY-MM',end|null,is_current,duration_months,bullets[],skills[],confidence,
            employment_type full_time|internship|freelance|contract|part_time, date_text, date_precision}],
education[{degree_level,degree_raw,field,institution,start_year,end_year,gpa,gpa_scale,confidence}],
projects[{name,description,skills[],links[]}], certifications[{name,issuer,year}], languages[{name,proficiency}],
total_experience_months, total_experience_years, seniority_estimate fresher|junior|mid|senior|lead,
average_tenure_months, longest_gap_months, management_months,
field_confidence{}, overall_confidence, warnings[], sections_detected[{name,heading,start_line,end_line}],
redacted_fields[], integrity{flags[{code,severity,message,details}],risk_score,fingerprint{simhash,text_sha256,shingles},metadata},
probe_plan{seniority,topics[{topic,reason_code,difficulty,evidence_snippets[],suggested_angles[],weight}],
           verification_claims[{claim,kind,source}],total_experience_months,integrity_notes[]}
```

Conventions: months are **inclusive** (`Jan 2020 - Mar 2020` = 3). Total experience is the **union** of all dated
intervals (overlaps and internships counted once; `Present`/`Current`/`Till date`/`Ongoing`/`Now` = today; future ends
clipped). Year-only dates are conservative (`2019 - 2021` = 24 months). Seniority: fresher < 12 months, junior < 36,
mid < 60, senior < 96, lead beyond; a lead/principal/manager/architect title bumps one level only when the months are
already >= 60 % of the next band. `skills[].experience_months` is the union of the intervals of roles whose text
evidences the skill (implied skills included); `months` carries the same figure and `last_used` is the latest end
month among those roles (`null` when no dated role uses the skill). `average_tenure_months` is the mean time per
employer (promotions merged, internships excluded). `longest_gap_months` is the longest stretch between dated roles,
or since the last one when none is current. `management_months` is the overlap-merged time in roles whose *title* is
managerial (manager, director, head, lead, VP, C-level, supervisor, president; account/product/relationship/community/
social media/customer success "manager" and "lead generation" do not count). Warnings are short codes, e.g. `truncated_pages`,
`ocr_unavailable_scanned_pdf`, `hidden_text_removed`, `protected_attributes_removed`, `timeline_overlap_fulltime`,
`experience_section_not_found`, `pdf_repaired`, `ocr_text_layer`, `ocr_failed`, `active_content_scan_partial`, `no_contact_name`, `no_experience_found`, `text_truncated`, `line_truncated`,
`stage_failed:<stage>`.

## Safety policy (ingestion)

* Type from content; extension mismatch is only an `extension_mismatch` info flag.
* Every format is under the same byte limit, text/line caps and time budget. ODT gets the DOCX zip-bomb and DTD
  checks. RTF with `\objupdate` raises `MaliciousFile`; embedded objects and pictures are skipped. HTML scripts are
  ignored and nothing is fetched. Images over 40 megapixels raise `FileTooLarge`. Markup formats keep at most 5000 lines.
* > 10 MB -> `FileTooLarge`; PDF > 200 pages -> `TooManyPages`; 20 < pages <= 200 -> first 20 parsed + `truncated_pages`.
* Password protected PDF -> `EncryptedFile`. Corrupt containers -> `ResumeParseError`/`UnsupportedFormat`.
* DOCX: member count, total/actual decompressed size, per-member ratio, path traversal; members are read through a
  bounded reader (declared sizes are not trusted); XML must be UTF-8 or UTF-16, at most 8 MB per member with at most
  400,000 tags and 400,000 attributes; a DTD/entity declaration is rejected, parser runs with
  `resolve_entities=False, no_network=True`. An external template, object, frame or subdocument in any `.rels` member
  raises `MaliciousFile`; external hyperlinks are allowed.
* PDF: the non-stream parts of the file, as uploaded and as re-serialised by PDFium (object streams unpacked, name
  escapes and encryption removed), are scanned for `/JavaScript /JS /Launch
  /EmbeddedFile(s) /OpenAction /AA /AcroForm /XFA /RichMedia /SubmitForm`. **`/Launch`, or JavaScript together with
  `/OpenAction` or `/AA`, raises `MaliciousFile`.** Everything else is reported as `pdf_active_content`; nothing is executed.
* A PDF whose trailer was cut off is reopened with a recovered one and reported as `pdf_repaired`.
* PDFium is not thread-safe: every call into it is serialised by one process-wide lock (`resume.pdf.LOCK`); use
  `parse_resume_isolated` for parallel parsing.
* Cooperative `time_budget_s`; extracted text is capped (`Limits.max_text_chars`, `max_line_chars`).

## Integrity flag catalogue

| code | severity | notes |
|---|---|---|
| `hidden_text` | low (<20 chars) / medium / **high (> 50 chars)** | PDF: white/near-white on a light backdrop (judged from the rendered page), render mode 3, zero opacity, < 3 pt, off-page, words that leave no trace on the rendered page (`covered_text`: painted over, or in the colour of the panel behind); DOCX `vanish`, tiny, near-white or the colour of its shading (styles, document defaults and theme colours resolved), unshown `mc:AlternateContent` choices; ODT hidden text and paragraphs. Excluded from all extraction, sample <= 200 chars in `details` |
| `prompt_injection_text` | high | instructions aimed at an AI screener (visible or hidden); never forwarded unsanitised |
| `keyword_stuffing` | medium / high | > 60 listed skills (> 100 = high), repeated-token runs, skills repeated >= 10x without sentences |
| `timeline_overlap_fulltime` | low | full-time roles at *different* companies overlapping > 3 months (also warning code) |
| `timeline_future_dates` | low (end) / medium (start) | future end is clipped to today |
| `start_after_end` | medium | role excluded from totals |
| `implausible_experience` | medium | role starts long before the earliest listed education ended, or total exceeds the time available (no age is ever computed) |
| `employment_gap` | info | > 12 months between roles / since the last role |
| `skill_without_evidence` | info / low | skills only in a skills list or summary |
| `too_many_jobs_short_tenure` | info / low | >= 4 (>= 6) full-time roles under 12 months |
| `duplicate_content` | info / low | same bullet in several roles |
| `contact_missing` | info / low / medium | no phone / no e-mail / neither |
| `template_text` | low / medium | placeholders such as "Your Name", lorem ipsum |
| `pdf_active_content` | info .. high | see policy above |
| `latex_file_commands`, `rtf_embedded_object`, `embedded_macros` | low / medium / medium | present, never run |
| `metadata_anomaly` | low / medium | creation/modification dates in the future or reversed (producer/creator reported, never judged) |
| `non_printable_chars` | info / medium | garbled fonts / encodings |
| `experience_claim_mismatch` | low | "10+ years of experience" vs dated roles |
| `extension_mismatch`, `truncated_pages` | info | |

`risk_score` = 1 - prod(1 - w) with w = 0.45 / 0.20 / 0.07 / 0 for high / medium / low / info. Flags are signals for review,
phrased neutrally; many have innocent explanations. **Protected attributes** (date of birth, age, gender, marital
status, nationality, religion, caste, ethnicity, family names, passport/visa/ID numbers, photo) are dropped before any
analysis and never appear in the output; `redacted_fields` lists the categories seen. Nothing is inferred from names.

`integrity.fingerprint`: `text_sha256` (exact, normalised text) and a 64-bit SimHash over normalised word 3-shingles;
`similarity()` = `1 - hamming/64` (near duplicates > 0.9, unrelated resumes ~0.5).

## Probe plan

`reason_code` in `claimed_expert_no_evidence, recent_primary_skill, gap_period, career_switch, short_tenure,
leadership_claim, project_depth, education_fundamentals, skill_breadth_vs_depth, integrity_flag_verification`.
Difficulty = f(per-skill months, seniority) (freshers capped at medium, seniors floored at medium). The best topic of every
reason is kept first, then the rest by weight. `verification_claims` are numbers the candidate asserts (team size, %,
money, scale, multipliers). `to_prompt_context()` is single-line, control-char free, backtick free, strips
role/template markers, replaces instruction-like phrases with `[removed]`, caps every embedded snippet (<= 90 chars)
and the whole block (`max_chars`).

`skills` is ordered by `confidence`, the best place a skill appears: skills section 1.0, job text 0.9,
certifications 0.8, summary 0.6, projects 0.5, anything else (publications, free prose) 0.3; implied skills get
0.6 x their source. Equal confidence keeps document order.

A right-aligned column of dates and places beside an entry (RenderCV "classic" and "sb2nov" themes) is read as part
of the entry, not as a second page column.

## Skill taxonomy - how to extend

`data/skills.json` (lazy-loaded with `importlib.resources`, cached): `{"weak_surfaces": [...], "skills": [...]}`. A skill:

```json
{"name": "Kubernetes", "category": "cloud_devops", "aliases": ["k8s", "kubectl"], "implies": ["Docker"]}
{"name": "Go", "category": "programming_language", "aliases": ["golang"], "ambiguous": true, "case_sensitive": true,
 "requires_context": ["goroutine", "grpc", "backend"]}
```

* Matching is case-insensitive, token-bounded; spaces and hyphens in a form are interchangeable; use the exact written
  form of symbols (`c++`, `.net`, `node.js`, `ci/cd`). Each surface form must belong to one skill (the skill whose *name*
  is the surface owns it).
* `ambiguous`: its name (single word <= 10 chars) and any alias <= 3 chars need context. Append `?` to an alias (`"spark?"`)
  to make just that alias ambiguous. Letters-only surfaces of <= 2 chars are always ambiguous. `weak_surfaces` lists common
  English words that are only accepted as items of a skills list/section.
* Context = skills section, a delimited list with >= 2 other recognised skills, or a `requires_context` word within +-1 line.
* `case_sensitive`: surfaces <= 4 chars (`AI`, `SRE`, `iOS`) must be written in canonical/upper case outside skill lists.
* `implies` creates `implied: true` skills (React -> JavaScript) that inherit evidence and months.
* `category: "soft_skill"` goes to `soft_skills`. Names must stay unique and every `implies` entry must name a skill.

## Limitations (honest list)

* Heuristic parsing: unusual layouts (3+ columns, text in images, heavily graphical templates, timeline layouts with
  dates in a separate column) can still mis-order text or mis-assign title/company. Confidence values are heuristics, not
  calibrated probabilities.
* Title/company assignment relies on lexicons; unusual job titles without a known title word are classified by position.
* PDF words are judged painted over only when their box renders as one flat colour, and only words with two or more
  letters or digits: a cover with other writing or a picture on top, clipping paths and hidden optional-content layers
  are **not** detected. DOCX backgrounds drawn as shapes, text-box fills, table-style shading and page colour are not
  resolved. Render-mode-3 text is kept (with
  an `ocr_text_layer` warning) only when it is the searchable layer of a scan: a picture covering over 60 % of the
  page and next to no visible text.
* OCR needs `pytesseract` + the `tesseract` binary (found on `PATH`, `TESSERACT_CMD`, or the default Windows /
  Homebrew location); without them images and scanned PDFs raise `EmptyResume` (or yield the
  `ocr_unavailable_scanned_pdf` warning when some text exists). English language data only by default, so OCR can
  drop diacritics and misreads small or low-contrast text. Bold is not detected in images.
* Text in form fields and other annotations is not read.
* English-centric (month names, headings, degree names, skill aliases); Indian/US/UK conventions are best covered.
* Photo detection is a size/position heuristic on page-1 images (DOCX: inline picture size).
* The taxonomy is curated, not exhaustive; unknown tools are simply not recognised.
* Markup formats have no layout: HTML columns built only by CSS classes are read in source order; CSS is honoured
  only for inline styles and simple `.class` / `#id` hiding rules.
* A skill word in a job title or project ("DevOps Engineer" -> DevOps) counts as a mention, even if the candidate
  did not list it. Employer and school names, and degree subjects, are not counted.
* Letter-spaced headings are recognised; a letter-spaced *name* is not.
* PDFium (native code) parses PDFs in-process: use `parse_resume_isolated` for untrusted uploads.
* Integrity flags are signals, not proof of anything; the plausibility checks compare role dates with education dates only.

## Dependencies

`pypdfium2` (BSD-3-Clause / Apache-2.0), `lxml` (installed with `python-docx`), `rapidfuzz`, `phonenumbers`,
`email-validator`, `Pillow` (page rendering for the white-text check and OCR) and optionally `pytesseract`. The LaTeX, RTF, ODT, HTML and
Markdown readers need nothing beyond the standard library and `lxml`.

## Measured accuracy

**Held out (the figure to quote).** 11 PDFs from [jankapunkt/latexcv](https://github.com/jankapunkt/latexcv),
[zachscrivena/simple-resume-cv](https://github.com/zachscrivena/simple-resume-cv) and
[deedy/Deedy-Resume](https://github.com/deedy/Deedy-Resume): mostly graphical, multi-column templates, several by one
author, so harder than a typical resume and not a random sample. Expected values were written from page images before
the engine saw the files; run once, nothing tuned afterwards. Job dates compared by year.

| field | precision | recall | correct / expected |
|---|---|---|---|
| name | 0.86 | 0.55 | 6 / 11 |
| email | 1.00 | 1.00 | 11 / 11 |
| phone | 1.00 | 1.00 | 6 / 6 |
| job found | 0.71 | 0.63 | 24 / 38 |
| job title | 0.38 | 0.34 | 13 / 38 |
| company | 0.53 | 0.47 | 18 / 38 |
| job dates | 0.62 | 0.55 | 21 / 38 |
| education | 0.31 | 0.59 | 10 / 17 |
| skills (listed ones) | - | 0.87 | 85 / 98 |

Failures seen there: a very large or decorated header loses the name; section titles set vertically or a date badge in
its own column can lose the whole experience section; "Master project" / "Semester abroad" rows are reported as extra
degrees; timeline and chart layouts give little structure.

**Tuned (regression baselines only, the code was fixed against these).**

* 39 documents (public LaTeX templates and compiled PDFs plus generated files in every format), "before" being the
  PDF/DOCX/TXT-only engine -> now: name 0.51 -> 0.95 recall, job title 0.61 -> 1.00, company 0.49 -> 1.00, job dates
  0.74 -> 1.00, education 0.67 -> 1.00, skills 0.79 -> 1.00 (precision 0.91); email 1.00, phone 0.95.
* RenderCV's nine example themes: held out at first (two themes lost every job title), then fixed; now all jobs and
  degrees are exact on all nine.
