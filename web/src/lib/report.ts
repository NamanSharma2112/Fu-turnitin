// How the results are grouped, and what each group means for the author.
import type { CheckOut, Difference, ResultOut, RevisionOut, Status, WorkRecord } from "../api/types.ts";
import { count } from "./words.ts";

export type Group = Status | "by_hand";
export type View = "todo" | Group | "citations";

export const LABELS: Record<Group, string> = {
  retracted: "Retracted or withdrawn",
  differs: "Details differ",
  unverified: "Couldn’t verify",
  not_checked: "Not checked",
  by_hand: "Checked by hand",
  verified: "Verified",
};

export const MEANING: Record<Group, string> = {
  retracted: "The work exists, but it was retracted or withdrawn. Don’t rely on it without saying so.",
  differs: "The work exists, but some details don’t match. Check them against the work itself.",
  unverified:
    "No database has it. That doesn’t mean it’s wrong: books, theses, web pages, and older or non-English works are often missing. Open the source yourself and make sure it says what you cite it for.",
  not_checked: "A database didn’t answer, so these aren’t finished. Run the check again later.",
  by_hand: "You looked these up yourself. Your note stays with the reference until you change the reference.",
  verified: "Found, and the details agree. Whether the work supports your point is for you to judge.",
};

/** The most serious first. */
export const TO_DO: Group[] = ["retracted", "differs", "unverified", "not_checked"];
export const GROUPS: Group[] = [...TO_DO, "by_hand", "verified"];

export const FIELDS: Record<Difference["field"], string> = {
  title: "Title",
  authors: "Authors",
  year: "Year",
  doi: "DOI",
  arxiv: "arXiv number",
};

export function groupOf(result: ResultOut): Group {
  return result.status !== "verified" && result.checked_by_hand ? "by_hand" : result.status;
}

/** A note on a verified reference is easy to miss among a hundred others, so those with one come first. */
export function notedFirst(results: ResultOut[]): { entries: ResultOut[]; noted: number } {
  const noted = results.filter(({ notes }) => notes.length > 0);
  return { entries: [...noted, ...results.filter(({ notes }) => !notes.length)], noted: noted.length };
}

/** One line about how far a draft is, for the list of projects. */
export function progressOf(draft: RevisionOut | null): string {
  if (!draft) return "No file yet";
  if (draft.state === "reading") return "Being read";
  if (draft.state === "unreadable") return "The file couldn’t be read";
  if (!draft.check) return `${count(draft.references, "reference")}, not checked yet`;
  return checkInWords(draft.check);
}

function checkInWords(check: CheckOut): string {
  if (check.state === "waiting") return "Waiting to be checked";
  if (check.state === "running") return `Being checked: ${check.done} of ${check.total}`;
  if (check.state === "failed") return "The check didn’t finish";
  const parts = (["verified", ...TO_DO] as Status[])
    .filter((status) => check.counts[status])
    .map((status) => `${check.counts[status]} ${SHORT[status]}`);
  return parts.join(", ");
}

const SHORT: Record<Status, string> = {
  verified: "verified",
  retracted: "retracted",
  differs: "with different details",
  unverified: "not verified",
  not_checked: "not checked",
};

/** "Daniel Kahneman, Amos Tversky (1979). Prospect theory. Econometrica." */
export function inWords(record: WorkRecord): string {
  const names = record.authors.slice(0, 3).map((author) => `${author.given} ${author.family}`.trim());
  const authors = names.join(", ") + (record.authors.length > 3 ? " and others" : "");
  const year = record.years.length ? `(${record.years[0]})` : "";
  return [`${authors} ${year}`, record.title, record.venue ?? ""]
    .map((part) => part.trim().replace(/\.$/, ""))
    .filter(Boolean)
    .map((part) => (/[?!…]$/.test(part) ? part : `${part}.`))
    .join(" ");
}

export interface Piece {
  text: string;
  differs: boolean;
}

/** Cuts the printed entry into pieces, so the details that differ can be marked where they stand. */
export function mark(raw: string, differences: Difference[]): Piece[] {
  const marks = differences
    .filter((difference) => difference.printed)
    .map(({ field, printed }) => {
      // A year can also be part of the title, so the one in brackets goes first.
      const bracket = field === "year" ? raw.indexOf(`(${printed}`) + 1 : 0;
      const start = bracket || raw.toLowerCase().indexOf(printed.toLowerCase());
      return { start, end: start + printed.length };
    })
    .filter(({ start }) => start >= 0)
    .sort((a, b) => a.start - b.start);
  const pieces: Piece[] = [];
  let at = 0;
  for (const { start, end } of marks) {
    if (start < at) continue;
    pieces.push(
      { text: raw.slice(at, start), differs: false },
      { text: raw.slice(start, end), differs: true },
    );
    at = end;
  }
  pieces.push({ text: raw.slice(at), differs: false });
  return pieces.filter((piece) => piece.text);
}
