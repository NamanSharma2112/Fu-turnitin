# Thesis Checker: build plan

Status on 29 December 2026: Phase 1, the reference checker, is built. Phases 2 to 5 are still plans. "Thesis Checker" is a working title.

What is said about Phase 1 below describes what was built, and [section 11](#phase-1-reference-checker-built) says how it measured up.

## 1. What we're building

A web app that authors run on a thesis or paper before submitting it. It answers four questions:

| Question | Feature |
|---|---|
| Is any text too close to a source, or missing quotation marks or a citation? | Overlap check |
| Does every reference exist, with the right details? | Reference check |
| Is AI use declared the way the university asks? | AI-use log and declaration |
| Can the author show how the document was written? | Authorship record |

The app finds problems and shows the evidence. The author makes every fix.

**Limits the product must state clearly**

- It can't see Turnitin's private store of student papers, or paywalled papers the author hasn't supplied. Its percentages won't match Turnitin's.
- "Couldn't verify" doesn't mean a reference is fake. Many books, reports and regional journals aren't indexed.
- The authorship record shows which drafts existed and when. It can't prove who typed them.

## 2. Rules the design must keep

Each rule gets an automated test.

1. **No rewriting.** The app never writes, rephrases or suggests replacement text, and contains no text-generating model.
2. **No AI-likelihood score.** Detectors are unreliable in both directions, and a score invites people to write to the score instead of declaring what they used.
3. **Rewording alone never closes an issue.** An issue closes when the source is cited (and quoted, if the wording is the same), when the passage is removed, or when the author dismisses it with a written reason. Dismissals appear in the report.
4. **Percentages always come with a breakdown:** quoted and cited, cited only, and uncited. There is no pass mark.
5. **Theses stay private.** One author's thesis is never used as a source for another. Section 9 lists everything that leaves the server.

## 3. How it's used

1. Create a project and upload the thesis as DOCX or PDF. LaTeX authors upload the PDF and the `.bib` file.
2. Add the papers they worked from, as PDFs or a Zotero export.
3. Run the checks.
4. Work through the issues, each shown side by side with its source.
5. Upload the next draft. Only changed parts are checked again.
6. Export the report, the AI-use declaration and the authorship record.

## 4. Architecture

```
Browser (React)
    |  HTTPS, session cookie
    v
API server (FastAPI) ------> Postgres + pgvector
                              records, job queue, vectors
                                   ^
                                   |
                              Worker (Python)
                               |-- checking engine
                               |-- GROBID container (reads PDFs)
                               |-- sentence model (runs locally)
                               '-- outbound calls: OpenAlex, Crossref,
                                   DataCite, timestamp authority

Uploaded files: a folder on the same server, on an encrypted disk
```

Phase 1 has all of this except GROBID, the sentence model and the timestamp authority. Encrypting the disk is up to whoever runs the server.

| Part | Choice | Why |
|---|---|---|
| Checking engine | Plain Python package with no web or database code | Can be tested alone, and also powers a command-line tool |
| API | FastAPI, Pydantic, SQLAlchemy, Alembic | Same language as the engine |
| Background jobs | Procrastinate | Keeps jobs in Postgres, so there's no Redis to run. MIT licence, last released November 2026. The project is looking for maintainers, so it sits behind a small interface we can swap |
| Database | Postgres with pgvector | Records, jobs and vectors in one place |
| PDF reading | GROBID 0.9.1, lightweight image | Finds sections, sentences and references. Apache 2.0. Needs about 4 GB of memory for full documents |
| DOCX reading | The raw XML, with lxml | Footnotes and embedded citation data are only there |
| Sentence similarity | multilingual-e5-small, run locally | MIT licence, small enough for a CPU, and no text leaves the server. Compare with Qwen3-Embedding-0.6B (Apache 2.0) in Phase 3 |
| Front end | React, TypeScript, Vite. Biome for style, Playwright for tests in a browser | Few parts to keep up to date |
| Deployment | Docker Compose on one server, with Caddy for HTTPS | Target size: 4 cores, 8 GB of memory |

**Licences to avoid:** PyMuPDF is AGPL, so using it would mean publishing the app's source or buying a licence. Linq-Embed-Mistral scored best in the benchmark in section 5.3 but is licensed for non-commercial use only.

```
engine/    parsing, matching, references, report (no web, no database)
server/    API, worker, database migrations
web/       React app
evals/     labelled test sets and scoring scripts
deploy/    HTTPS settings, a trial run of the containers, later backups
```

`Dockerfile` and `compose.yaml` are in the top folder, where Docker looks for them.

## 5. How each part works

### 5.1 Reading the document

- Split the text into sections, paragraphs and sentences. Each piece keeps its exact position in the original, so highlights land in the right place.
- Mark quotations, in-text citations, equations and the reference list. Quotations and citations decide how a match is labelled. Equations and the reference list are left out of matching.
- Read embedded citation data first. DOCX files made with Zotero, Mendeley or EndNote carry structured references, which avoids guessing from printed text.
- Clean the text for matching only: join hyphenated line breaks, normalise ligatures and quotation marks, drop zero-width characters, and map look-alike letters.
- Warn the author about hidden or look-alike characters. They often arrive through copying from PDFs, and Turnitin flags them for review.

### 5.2 Reference check

1. Take structured references from `.bib`, `.ris` or the DOCX when available. Otherwise split the printed list into its entries, and guess where in each one the title is.
2. Look every reference up, from the quickest way to the slowest. It drops out as soon as a record agrees with it:
   1. By DOI or arXiv number in OpenAlex, 50 per call. Numbers it doesn't know go to Crossref, DataCite and doi.org, which says whether they exist at all.
   2. By the first words of the title. OpenAlex answers this for free.
   3. By year, volume and first page, which finds the version that is cited and doesn't mind a misspelt title.
   4. By other parts of the title, and by a search for all its words.
   5. What is left goes to Crossref and DataCite, one search each. This is slow, so it stops after 90 seconds.
3. Compare the title, all the printed authors and the year ourselves. A search hit is not a match: in a trial for this plan, Crossref answered an invented reference with an unrelated paper.
4. Before reporting a difference, look at the publisher's own record in Crossref.
5. Cross-check the document: cited but not listed, listed but never cited, and duplicates.

OpenAlex also has a reference check of its own, 100 per call, but only for those with a key. It is built in and runs first if a key is set. It has only been tested with imitated answers.

| Result | Meaning |
|---|---|
| Verified | Found, and the details agree. A note points out small slips, such as a misspelt name |
| Details differ | Found, but the title, authors, year, DOI or arXiv number don't match. Shows which |
| Couldn't verify | Not found in any database. Check by hand |
| Retracted or withdrawn | Found, but pulled from the record |
| Not checked | A database that may well have it didn't answer. Run the check again later |

False alarms are the main quality risk. A 2026 test of six existing checkers wrongly flagged 25% to 74% of 68 genuine references, partly through PDF extraction errors and gaps in database coverage ([Badalova and Mayr](https://arxiv.org/abs/2607.22693)). Hence the structured input, the several databases, and a "Couldn't verify" label kept separate from "Details differ".

Author names must always be compared. In an audit of about 9,000 references, most of the few invented ones attached made-up authors to a real work ([İlter](https://arxiv.org/abs/2601.17431)).

### 5.3 Overlap check

**Where sources come from, in this order**

1. The author's own library. The papers they read are the likeliest origin of accidental copying.
2. Cited papers with open full text, fetched from OpenAlex already parsed.
3. The wider open literature, if the author turns it on. Distinctive uncited phrases go to OpenAlex's exact phrase search.

**Two kinds of matching**

- **Same wording.** Winnowing over 5-word sequences with a window of 4 guarantees that any shared run of 8 or more words is found. Nearby runs are merged, so a lightly edited passage shows as one match.
- **Same meaning.** Sentence vectors shortlist candidates, then word overlap and sentence order confirm them. Three or more sentences that track one source in the same order are grouped, because rewording an argument step by step still needs a citation.

Exact search can't do this alone. In a trial for this plan, a 9-word phrase found its source paper in OpenAlex, and a lightly reworded version found nothing.

| What was found | Label | What the author should do |
|---|---|---|
| Same wording, no quotation marks, no citation | Copied without quotation or citation | Quote and cite, or remove |
| Same wording, cited, no quotation marks | Missing quotation marks | Add them |
| Same wording, quoted, no citation | Missing citation | Cite the source |
| Same meaning, no citation | Possible uncited paraphrase | Review, and cite if it came from there |
| Same meaning, cited, wording very close | Too close to the source | Quote it, or explain it independently and keep the citation |
| Match cites a different source | Different source cited | Check which one is right |
| Quoted and cited | No issue | None |

- Phrases common to many papers are ignored, and the report says how many.
- Sources can be marked as the author's own earlier work. Those matches get their own label, because many universities have rules on reuse.
- Same-meaning matches are shown as "please review", not as errors. In the PAN 2025 benchmark for AI-paraphrased passages, the best method reached 82% recall at 58% precision ([PAN 2025](https://arxiv.org/abs/2510.06805)).

### 5.4 Issues across drafts

- Each new draft is aligned with the last one, so an issue follows its passage when text moves or changes.
- An open issue never disappears silently. If its passage can't be found, the author confirms whether it was removed or where it went.
- The source link stays with the passage. After a rewrite, the issue becomes "still needs a citation to this source".

### 5.5 AI-use log and declaration

| University | Status | What it asks for |
|---|---|---|
| [Dublin City University](https://www.dcu.ie/sites/default/files/registry_access/2026-09/guidance-for-doctoral-students-and-supervisors-on-reporting-use-of-gen-ai_september_2026.pdf) | Required since September 2025 | Tools and purpose, or a statement of non-use. Suggested appendix: tools, outputs, prompts, iterations, critical reflection |
| [Auckland](https://www.auckland.ac.nz/en/about-us/about-the-university/policy-hub/research-innovation/doctoral-study/undertaking-research/generative-artificial-intelligence-in-doctoral-research-guidelines.html) | Current version takes effect 1 January 2027 | Which tools, for what purpose, and how outputs were verified |
| [McGill](https://www.mcgill.ca/gps/files/gps/generative_ai_statement_for_thesis_students_may_1_2026_2.pdf) | Recommended since May 2026, may become mandatory | A fixed statement, plus tools, purpose, extent, verification and effect on the research |

- **Log fields:** tool, version, dates, purpose, sections affected, extent, outputs used, prompts, how the output was checked, and effect on the research. This covers all three universities.
- **Templates** hold the fields and layout. Authors paste in any wording their university fixes, so the app never ships an outdated statement.
- **The "no AI used" statement is unavailable while the log has entries.**

Dublin City University tells examiners not to use AI detectors, and Auckland rules out external ones. There, the declaration and the oral defence carry the weight, which is why this feature matters more than any score.

### 5.6 Authorship record

- Every upload is stored as a draft with its SHA-256 hash, time, word count and changes by section.
- Optionally, a public timestamp authority (RFC 3161) signs the hash, so the date doesn't depend on trusting our server. Only the hash is sent.
- The export is a readable timeline plus the files needed to verify it elsewhere.

## 6. Data model

**Built in Phase 1**

| Table | Holds |
|---|---|
| `users` | Email, password hash |
| `logins`, `failed_logins` | Who is signed in, and recent wrong passwords, to slow down guessing |
| `projects` | Owner, title |
| `revisions` | Draft number, file name, size and hash, upload time, and the references and citations read from it. Not the text |
| `checks` | State, progress, problems with citations |
| `results` | What was found for each reference of a check, by which version, and when |
| `checked_by_hand` | The author's note on a reference they looked up themselves |
| `outbound_log` | What was sent to which service, and when |

**Planned**

| Table | Holds |
|---|---|
| `projects`, more fields | Language, citation style, whether outside search is on |
| `paragraphs`, `sentences` | Text, position, section, type, sentence vector |
| `sources`, `source_sentences` | Origin (library, cited, open search), licence, own-work flag, text, vectors |
| `fingerprints` | Hash and position for same-wording matching |
| `issues` | Type, source, state (open, resolved, dismissed), reason |
| `issue_spans` | Where an issue sits in each draft and in its source |
| `ai_uses` | The log fields from section 5.5 |

Everything except accounts hangs off a project, so deleting a project deletes its files, rows and vectors.

## 7. API

**Built in Phase 1**

```
POST   /api/auth/login, /api/auth/logout, /api/auth/password
GET    /api/auth/me                                who is signed in
GET    /api/projects                               also POST
GET    /api/projects/{id}                          with its drafts and checks. Also PATCH and DELETE
POST   /api/projects/{id}/revisions                upload a draft
GET    /api/projects/{id}/revisions/{id}           what was read from it. Also DELETE
POST   /api/projects/{id}/checks                   start a check
GET    /api/checks/{id}                            progress
GET    /api/checks/{id}/report                     the results
PUT    /api/projects/{id}/checked-by-hand/{key}    note what you found yourself. Also DELETE
GET    /api/projects/{id}/outbound                 everything that was sent
GET    /api/health
```

**Planned**

```
POST   /api/projects/{id}/sources          upload PDFs, .bib, .ris or a Zotero export
GET    /api/projects/{id}/issues
PATCH  /api/issues/{id}                    resolve, or dismiss with a reason
GET    /api/projects/{id}/ai-uses          also POST, PATCH and DELETE
POST   /api/projects/{id}/declaration      build from the log and a template
GET    /api/projects/{id}/record           authorship timeline
GET    /api/projects/{id}/export           DOCX, HTML or JSON
```

Checks run as background jobs. Failed calls to outside services retry with increasing delays. If a service stays down, the check goes on without it. The report names it, and marks what it would have settled as "not checked".

## 8. Outside services and cost

Limits checked on 28 and 29 December 2026.

| Service | Used for | Free limits |
|---|---|---|
| [OpenAlex](https://help.openalex.org/access/example-costs/) | References, full text, phrase search | $0.10 of use a day without a key, $1 with a free one. $1 per 1,000 searches, $0.10 per 1,000 lookups by number or page, $0.01 per full text. Looking up the first words of a title is free |
| [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) | Second opinion on references | 1 search at a time, or 3 with a contact email |
| [DataCite](https://support.datacite.org/docs/rate-limit) | Theses, datasets, preprints | 500 requests in 5 minutes, or 1,000 with a contact email. One search took 2 to 28 seconds on 29 December, when it was overloaded |

**Phase 1 runs without any key, by choice.** 200 references cost about $0.02, so the documented $0.10 covers roughly 900 a day for everyone who uses the same server.

**Later phases need more.** An example: a thesis with 120 cited papers in open full text, and 300 phrase searches.

| Item | Cost |
|---|---|
| 200 references | $0.02 |
| 120 full texts | $1.20 |
| 300 searches | $0.30 |
| **First full check** | **$1.52** |

Without a key, that would use up the free allowance of 15 days. Phase 2 therefore starts with the papers authors upload themselves, and full texts from OpenAlex stay an option for those who set a key. Later checks reuse stored results.

**OpenAlex's own copy of its data** ([snapshot](https://help.openalex.org/access/snapshot/)) would do away with limits and keep every reference on the server. The part with the works alone is about 675 GB compressed, before building a search index over it. That is out of proportion for one lab, but worth another look for a public service.

CORE, another open-access index, is left out for now because its terms for this kind of use couldn't be confirmed.

## 9. Privacy and security

| What leaves the server | Goes to | When |
|---|---|---|
| Titles, authors, years, pages and DOIs from the references | OpenAlex, Crossref, DataCite | When the reference check runs |
| DOIs that none of the databases know | doi.org | When the reference check runs |
| DOIs of cited papers | OpenAlex | When fetching open full text |
| Short phrases from uncited passages | OpenAlex | Only if outside search is on. Off by default |
| A file hash | Timestamp authority | Only if timestamps are on. Off by default |

- The outbound log shows the author exactly what was sent.
- The contact email for Crossref and DataCite is set by whoever runs the server, never taken from a user's account.
- Passwords are hashed with Argon2id. Sessions use secure, HTTP-only cookies with CSRF protection.
- Every query is limited to the signed-in user's projects, with tests that try to read someone else's.
- Uploads are untrusted: size limits, zip-bomb and XML entity protection, and parsing in a worker with time and memory limits.
- Logs never contain document text.
- Open access doesn't always mean free to republish. Source text stays inside the project, and the report shows only the matching passage with a link to the original.
- This repository is public. No real theses, API keys or restricted datasets go into it, and CI scans for secrets.

## 10. Quality targets

| Test set | Target | Measured |
|---|---|---|
| 150 references: 100 genuine (including books, theses and non-English works), 30 with wrong details, 20 invented | No invented reference marked "Verified". At most 5% of genuine ones marked "Details differ" | 0 of 20, and 2 of 100. [Details and limits](evals/references/README.md) |
| 200 references in one thesis | Under 5 minutes | 144 seconds. 197 of the 200 were read as separate references |
| 200 passages from CC BY papers: copied, lightly edited, paraphrased, properly quoted, and same-topic but unrelated | Same wording: 98% recall, 95% precision. Same meaning: 60% recall, 80% precision. Properly quoted and cited passages never flagged | Phases 2 and 3 |
| One 80,000-word document against 200 sources | Full check under 10 minutes on 4 cores and 8 GB | Phase 2 |

- If same-meaning matching misses its precision target, it ships switched off.
- The scoring scripts run on every engine change, and a drop of more than 2 points fails the build.
- The PAN 2025 dataset is for research use only and can't be redistributed, so the core tests don't depend on it.
- Other tests: position round-trips for every parser, recorded responses for outside services so CI makes no live calls, and browser tests of the main flow.

## 11. Build phases

Each phase ends with something usable.

### Phase 1: Reference checker (built)

- Project skeleton, CI, Docker Compose, login and projects.
- Upload of DOCX, `.bib` and `.ris`, with reference and citation extraction.
- OpenAlex, Crossref and DataCite checks, a results page and a command-line version.
- **Done when** the reference targets in section 10 are met and 200 references finish in under 5 minutes. **Both are met.**

It comes first because it is the smallest useful piece, and it catches references an AI tool invented.

**Added along the way**

- *Checked by hand:* an author who finds a reference themselves notes where. The note is required and appears in the report.
- Results are kept for 30 days, so a new draft only looks up references that are new, have changed or couldn't be verified last time. This was planned for Phase 3.
- A page that shows everything that was sent, changing one's password, and deleting a single draft.

**Not measured**

- The checks with an OpenAlex key and with a contact email. Both are built, but neither was available.
- Running out of OpenAlex's free allowance. This was only tried with imitated answers, because OpenAlex allows the cloud network used for building far more than the documented $0.10 a day.
- How well it does on lists in other alphabets. The test set has 17 references that aren't in English, all in Latin script.
- What authors make of it. Nobody but Claude has used it yet, and no person has reviewed the answers in the test set.

### Phase 2: Overlap check, same wording

- PDF reading through GROBID, the source library, and full text of cited papers.
- Same-wording matching, labels, the side-by-side view and the own-work flag.
- **Done when** the same-wording and speed targets are met.

### Phase 3: Same meaning, and tracking across drafts

- Same-meaning and step-by-step matching.
- Draft alignment, lasting issues, and rechecking only what changed.
- **Done when** the same-meaning targets are met, and in every scripted case rewording without citing leaves the issue open.

### Phase 4: Declaration and authorship record

- AI-use log, templates, draft timeline and optional timestamps.
- **Done when** exports carry every field in section 5.5, "no AI used" is blocked while the log has entries, and an exported record verifies on another machine.

This phase doesn't depend on Phases 2 and 3, so it can move earlier if a submission date is close.

### Phase 5: Open literature search and release

- Optional phrase search, report export, and a read-only link for supervisors.
- Backups, a security review and a deployment guide.
- **Done when** a passage copied from an open paper outside the library is found, a network test shows nothing is sent while outside search is off, and a restore from backup has been tested.

## 12. Risks

| Risk | Response |
|---|---|
| False alarms wear down trust | Precision targets, "please review" wording, and evidence shown for every flag |
| Someone tests copied text until it stops matching | Issues last across drafts, same-meaning matching, no rewriting, and unresolved items in the report |
| Authors read a clean report as a promise about Turnitin | The limits in section 1 appear on every report |
| OpenAlex changes its prices or terms | Services sit behind adapters, and Crossref can run the reference check alone |
| A database is slow or down | The check goes on without it, says so, and doesn't call a reference missing that this database may have. DataCite was overloaded for part of 29 December |
| PDF parsing goes wrong | Prefer DOCX and `.bib`, and show the author what was extracted before checking |

## 13. Open decisions

| Decision | Assumed for now |
|---|---|
| Who it's for: one person or lab, or a public service | One server with logins. A public service adds billing, abuse controls and an OpenAlex key per user |
| Languages | English first. The sentence model is multilingual, but citation rules and test sets need work per language |
| OpenAlex key | None. Phase 1 doesn't need one. Section 8 says what that means for later phases |
| Licence | None yet. The repository is public, but without a licence nobody else may use the code |
| Product name | Undecided. "Fu-turnitin", the name of the repository, contains a trademark, so it shouldn't become the product's name |

## 14. Sources

- [OpenAlex: checking references](https://help.openalex.org/api/checking-references/), [full text](https://help.openalex.org/access/fulltext/) and [example costs](https://help.openalex.org/access/example-costs/)
- [Crossref: access and rate limits](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/), and [DataCite: rate limits](https://support.datacite.org/docs/rate-limit)
- [GROBID: Docker images and memory](https://grobid.readthedocs.io/en/latest/Grobid-docker/) and [service endpoints](https://grobid.readthedocs.io/en/latest/Grobid-service/)
- [PAN 2025 plagiarism detection task](https://pan.webis.de/clef25/pan25-web/generated-plagiarism-detection.html) and [overview paper](https://arxiv.org/abs/2510.06805)
- [Detecting hallucinated and suspicious citations](https://arxiv.org/abs/2607.22693) and [Phantom citations or phantom detectors?](https://arxiv.org/abs/2601.17431)
- [Trinity College Dublin: Turnitin similarity report guide](https://www.tcd.ie/itservices/vle/staff-guides/assessment/turnitin/new-standard-assignment/viewing-the-enhanced-similarity-report/)
