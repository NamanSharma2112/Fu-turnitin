import assert from "node:assert/strict";
import { test } from "node:test";
import type { CheckOut, Difference, ResultOut, RevisionOut, WorkRecord } from "../api/types.ts";
import { groupOf, inWords, mark, notedFirst, progressOf } from "./report.ts";
import { count, date, list, size, times } from "./words.ts";

const raw = "Kahneman, D., & Tversky, A. (1982). Prospect theory. Econometrica, 47(2), 263–291.";

function differs(field: Difference["field"], printed: string, found: string): Difference {
  return { field, printed, found, belongs_to: null };
}

test("the details that differ are marked where they stand in the entry", () => {
  const pieces = mark(raw, [
    differs("title", "Prospect theory", "Prospect Theory: An Analysis"),
    differs("year", "1982", "1979"),
  ]);
  assert.deepEqual(
    pieces.filter((piece) => piece.differs).map((piece) => piece.text),
    ["1982", "Prospect theory"],
  );
  assert.equal(pieces.map((piece) => piece.text).join(""), raw);
});

test("a detail that isn’t printed word for word changes nothing", () => {
  const pieces = mark(raw, [differs("authors", "Smith", "Kahneman"), differs("doi", "", "10.2307/1914185")]);
  assert.deepEqual(pieces, [{ text: raw, differs: false }]);
});

test("the year in brackets is marked, and a DOI in any case", () => {
  const entry = "Lee, A. (1968). Paris 1968. https://doi.org/10.1000/ABC";
  const pieces = mark(entry, [
    differs("year", "1968", "1969"),
    differs("doi", "10.1000/abc", "This DOI isn't registered"),
  ]);
  assert.deepEqual(pieces, [
    { text: "Lee, A. (", differs: false },
    { text: "1968", differs: true },
    { text: "). Paris 1968. https://doi.org/", differs: false },
    { text: "10.1000/ABC", differs: true },
  ]);
});

test("an arXiv number is marked, however it is written", () => {
  const pieces = mark("Lee, A. (2012). arXiv:1203.6838 [hep-ph].", [
    differs("arxiv", "1203.6838", "Belongs to “Another paper”"),
  ]);
  assert.deepEqual(
    pieces.filter((piece) => piece.differs).map((piece) => piece.text),
    ["1203.6838"],
  );
});

test("verified references with a note come first, and otherwise keep their order", () => {
  const results = [["a"], ["b", "A note"], ["c"], ["d", "Another"]].map(
    ([key, ...notes]) => ({ key, notes }) as ResultOut,
  );
  const { entries, noted } = notedFirst(results);
  assert.equal(noted, 2);
  assert.deepEqual(
    entries.map(({ key }) => key),
    ["b", "d", "a", "c"],
  );
});

test("marks that overlap are only made once", () => {
  const pieces = mark("The year 1982", [differs("title", "year 1982", ""), differs("year", "1982", "1979")]);
  assert.deepEqual(pieces, [
    { text: "The ", differs: false },
    { text: "year 1982", differs: true },
  ]);
});

test("a work is described like a reference", () => {
  const record = {
    title: "What is a work?",
    authors: [
      { given: "Ann", family: "Lee" },
      { given: "", family: "Plato" },
      { given: "Bo", family: "Ek" },
      { given: "Cy", family: "Oh" },
    ],
    years: [2001],
    venue: null,
  } as unknown as WorkRecord;
  assert.equal(inWords(record), "Ann Lee, Plato, Bo Ek and others (2001). What is a work?");
  assert.equal(inWords({ ...record, authors: [], years: [], venue: "Ideas." }), "What is a work? Ideas.");
});

test("a note only counts while the reference isn’t verified", () => {
  const noted = { status: "unverified", checked_by_hand: { note: "Have the book", at: "" } } as ResultOut;
  assert.equal(groupOf(noted), "by_hand");
  assert.equal(groupOf({ ...noted, status: "verified" }), "verified");
  assert.equal(groupOf({ ...noted, checked_by_hand: null }), "unverified");
});

test("how far a draft is, in one line", () => {
  const draft = { state: "ready", references: 1, check: null } as RevisionOut;
  const check = { state: "running", done: 4, total: 9 } as CheckOut;
  assert.equal(progressOf(null), "No file yet");
  assert.equal(progressOf(draft), "1 reference, not checked yet");
  assert.equal(progressOf({ ...draft, check }), "Being checked: 4 of 9");
  const counts = { verified: 7, differs: 1, unverified: 1, retracted: 0, not_checked: 0 };
  assert.equal(
    progressOf({ ...draft, check: { ...check, state: "done", counts } }),
    "7 verified, 1 with different details, 1 not verified",
  );
});

test("numbers in words", () => {
  assert.equal(count(1, "draft"), "1 draft");
  assert.equal(count(1200, "entry", "entries"), "1,200 entries");
  assert.equal(size(900), "900 bytes");
  assert.equal(size(1536), "1.5 KB");
  assert.equal(size(1024 * 1024), "1 MB");
  assert.equal(size(50 * 1024 * 1024), "50 MB");
  assert.equal(list(["OpenAlex", "Crossref", "DataCite"]), "OpenAlex, Crossref and DataCite");
  assert.equal(list(["OpenAlex", "Crossref"], "or"), "OpenAlex or Crossref");
  assert.equal(times(1), "once");
  assert.equal(times(2), "2 times");
  assert.equal(date("2026-12-28T12:00:00Z"), "28 December 2026");
});
