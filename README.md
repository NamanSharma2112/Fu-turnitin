# Thesis Checker

Checks the references in a thesis or paper before it's submitted. Upload a draft, and it looks up every reference in three open databases ([OpenAlex](https://openalex.org), [Crossref](https://www.crossref.org) and [DataCite](https://datacite.org)): does the work exist, and are its title, authors, year and DOI right?

It also finds works that are cited but not listed, listed but never cited, or listed twice.

| Result | What it means |
|---|---|
| Verified | The work exists, and the details agree. A note points out small slips, such as a misspelt name |
| Details differ | The work exists, but its title, authors, year or DOI don't match. The report shows which |
| Couldn't verify | None of the databases has it. Look for it yourself, and note what you found |
| Retracted or withdrawn | The work exists, but it was pulled from the record |
| Not checked | A database didn't answer. Run the check again later |

It reads Word files (`.docx`) and reference lists (`.bib` and `.ris`). References inserted with Zotero, Mendeley, EndNote or Word itself are read from the data these programs leave in the file, which is more reliable than reading the printed text.

**What it can't tell you**

- "Couldn't verify" doesn't mean that a reference is fake. Many books, reports and regional journals aren't in these databases.
- "Verified" doesn't mean that the work supports your point. Only reading it can tell.
- It doesn't compare your text with other sources, so it says nothing about what Turnitin or another checker will report.

It never rewrites anything, and it doesn't guess whether text was written by AI.

This is the first of five parts. [PLAN.md](PLAN.md) describes the others: finding text that is too close to a source, a declaration of how AI was used, and a record of how the thesis was written.

## Try it on your computer

You need [Docker](https://docs.docker.com/get-started/get-docker/).

1. Copy `.env.example` to `.env`, and set `DATABASE_PASSWORD` in it.
2. Start the app. The first time takes a few minutes.

   ```bash
   docker compose up --build --detach
   ```

3. Make an account. It asks for a password.

   ```bash
   docker compose exec server thesis-server add-user you@example.org
   ```

4. Open <http://localhost:8000>. Only your own computer can reach it.

`docker compose down` stops the app and keeps your data. `docker compose down --volumes` also deletes every account, project and file.

## Put it on a server

1. Point a domain at the server, and open ports 80 and 443.
2. Set `DATABASE_PASSWORD`, `THESIS_PUBLIC_URL` and `COMPOSE_PROFILES=public` in `.env`.
3. Start it with the same command as above. It gets its HTTPS certificate by itself.

To update, get the new version and run the same command again.

- **Encrypt the disk.** Uploaded theses are stored as they are, in Docker's data folder.
- **You make the accounts.** There is no page for signing up. `thesis-server` has `add-user`, `set-password` and `delete-user`, all used as in step 3 above.
- **There is no backup yet.** It is planned for Phase 5.
- **Checks wait for each other**, because Crossref allows one search at a time. With an email address in `THESIS_CONTACT_EMAIL` it allows three.
- **Everyone shares OpenAlex's free daily allowance**, which is enough for roughly 900 references without a key. When it runs out, Crossref and DataCite still answer, and the report says that OpenAlex didn't.

## Use it from the command line

You need [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv sync --all-packages
```

```bash
uv run thesis-checker thesis.docx
```

`--list-only` shows what was read from the file and sends nothing. `--json` prints the result for other programs.

## What leaves your computer

| What | Goes to | When |
|---|---|---|
| Titles, authors, years and DOIs from your references | OpenAlex, Crossref, DataCite and doi.org | When you start a check |
| The email address in `THESIS_CONTACT_EMAIL`, if there is one | Crossref and DataCite | With every question to them |

The text of the thesis and the account of its author are never sent. Every project has a page that lists everything that was sent for it, and the command line has `--show-sent`.

## How accurate it is

It was measured once on 150 references that it had never seen before:

| | Verified | Details differ | Couldn't verify |
|---|---|---|---|
| 100 genuine | 79 | 2 | 19 |
| 30 with wrong details | 3 | 25 | 2 |
| 20 invented | 0 | 0 | 20 |

The answers were worked out by Claude, not by a person. [The test set's own page](evals/references/README.md) explains how, and what these numbers can't show.

## How long it takes

A thesis with 197 references took 2 minutes and 24 seconds, without any key or contact address.

Most of that time goes into references that OpenAlex doesn't have. Crossref and DataCite are asked about those one by one, so when one of the two is slow, even a short list can take two minutes. The next draft goes faster, because results are kept for 30 days. Only references that are new, have changed or couldn't be verified are looked up again.

## Work on the code

```
engine/    reads files and checks references. No web, no database
server/    the API, the background worker, and the database tables
web/       the pages, in React
evals/     the labelled references, and a script that scores the engine on them
deploy/    settings for HTTPS, and a trial run of the containers
```

You need uv, Node 22 and a Postgres database. The database here has no password and only your computer can reach it:

```bash
docker run --detach --name thesis-dev -p 127.0.0.1:5433:5432 -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg17
```

```bash
export THESIS_DATABASE_URL=postgresql://postgres@localhost:5433/postgres THESIS_PUBLIC_URL=http://localhost:5173
```

```bash
uv sync --all-packages && uv run thesis-server migrate && uv run thesis-server add-user you@example.org
```

Then run each of these in its own terminal, and open <http://localhost:5173>:

```bash
uv run thesis-server serve
```

```bash
uv run thesis-server work
```

```bash
cd web && npm ci && npm run dev
```

The tests don't ask the outside databases for anything. They need `THESIS_TEST_DATABASE_URL`, which can be the same database: they make their own next to it and remove it again.

| What | Command |
|---|---|
| Engine and server | `uv run pytest -n auto` |
| Scores on the labelled references | `uv run python evals/references/score.py` |
| Style and types | `uv run ruff check .`, `uv run mypy engine/src server/src`, and `npm run check` in `web/` |
| Pages | `npm test` in `web/` |
| Everything together, in a browser | `npm run build && npm run e2e` in `web/`, once after `npx playwright install chromium` |
| Containers | `python3 deploy/try.py` |

After changing the API, run `uv run python web/api_types.py` to update the types that the pages use.
