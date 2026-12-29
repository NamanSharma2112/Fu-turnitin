# Reference test set

150 references whose answers are known, used to score the reference check.

| Label | Number | Meaning |
|---|---|---|
| `genuine` | 100 | A real work. A careful examiner would correct nothing beyond typing slips. Shortened titles, shortened author lists, initials and reprints are all fine. |
| `wrong details` | 30 | A real work with a wrong author, year, title word or DOI. `wrong` says which. |
| `invented` | 20 | The work doesn't exist. |

The genuine ones are 50 articles, 17 books, 10 theses, 8 chapters, 8 reports or web pages, and 7 conference papers. 17 of them are in a language other than English.

## Running it

```bash
uv run python evals/references/score.py
```

This uses recorded answers and needs no internet. `--show` lists every reference with an unexpected result. `--live` asks the real services and records their answers again, which is needed after any change to what the engine asks. `--save` stores the scores in `scores.json`.

The run fails if a target is missed, or if a score is more than 2 points below the one in `scores.json`:

- No invented reference is marked "Verified".
- At most 5% of the genuine ones are marked "Details differ".

## Results

The first run, on 28 December 2026, live and without any keys.

The engine hasn't been tuned on this set since. Later changes came from other references: names written without a capital or with an umlaut, notes about spelling, arXiv numbers, the year of software, and which work is shown as the closest one. On the recorded answers, the scores are the same as before. This set has no arXiv numbers in it, so it says nothing about those.

| | Verified | Details differ | Couldn't verify |
|---|---|---|---|
| 100 genuine | 79 | 2 | 19 |
| 30 with wrong details | 3 | 25 | 2 |
| 20 invented | 0 | 0 | 20 |

Both targets are met. The run took 153 seconds and used $0.0164 of OpenAlex's free $0.10 a day.

- **The 3 wrong details that were verified:** two are books with a wrong year. The report says so in a note, such as "The database gives 1985", because a year that is one off, or another edition of a book, often isn't a mistake. The third is an article in two parts, cited with the subtitle of the wrong part. The database has no subtitle for it, so the report doesn't mention the mistake.
- **The 19 genuine ones it couldn't verify** are mostly books, book chapters, reports, web pages and theses that none of the databases hold. DataCite stopped answering during the run, which may have cost a few.
- **The 2 false alarms** were a paper mistaken for another one with nearly the same title, and a chapter cited under the title of its book.

With 20 invented references, a clean result still leaves room: the true rate of wrongly verified ones could be as high as 14% (95% confidence).

## Where the references come from

The genuine ones are lines from the reference lists of theses, articles and books published between 2006 and 2019, taken from [OpenAlex](https://openalex.org) (CC0). `found_in` is the work that cites them. They were printed before AI writing tools were common, so an AI tool didn't invent them. They keep the flaws they were found with, such as broken hyphenation, missing titles and typing slips.

They were drawn at random, with a fixed share for theses, articles, books and other languages. A second draw added theses and works cited by non-English papers, because the first had too few of both. 26 of the genuine references come from it. The works that cite them, and the cited works that OpenAlex links to, weren't in the data used for developing the engine.

The wrong details are of two kinds:

- 5 are mistakes the original authors made. Their note says "Found like this".
- 25 were made by changing one detail of another genuine reference.

The invented ones are 8 real titles with made-up authors, 8 that are made up entirely, and 4 with a DOI that belongs to another article or isn't registered. Their titles were searched for to make sure that no such work exists.

## How they were labelled

- Claude labelled them, by reading each one next to its OpenAlex or Crossref record, and by searching the web when there was none. **No person has reviewed the labels.**
- The labels were committed before the reference check was run on any of them. Later corrections are listed below.
- `confirmed_by` says where a genuine reference was confirmed. Some rest on weaker evidence than a database record, such as being cited in the same form by other papers.
- 44 of the 231 lines drawn were left out. 22 weren't usable as a single reference: garbled, several run together, or not a reference at all. The other 22 couldn't be confirmed, either to exist or in some detail.

Leaving out the unconfirmed ones makes the set a little easier than real life, because references that are hard to confirm by hand are also hard for the tool.

## Corrections to the labels

None yet.
