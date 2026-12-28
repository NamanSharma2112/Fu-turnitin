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
