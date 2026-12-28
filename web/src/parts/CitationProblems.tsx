import type { CitationProblem, ResultOut } from "../api/types.ts";

const KINDS: { kind: CitationProblem["kind"]; title: string; meaning: string }[] = [
  {
    kind: "not_listed",
    title: "Cited, but not in the list",
    meaning: "Add the source to your list, or correct the citation.",
  },
  {
    kind: "never_cited",
    title: "In the list, but never cited",
    meaning: "Cite it where you used it, or take it out of the list.",
  },
  {
    kind: "duplicate",
    title: "Listed more than once",
    meaning: "Keep one of the entries, and make sure every citation leads to it.",
  },
];

export function CitationProblems(props: { problems: CitationProblem[]; results: ResultOut[] }) {
  const printed = new Map(props.results.map(({ reference }) => [reference.id, reference.raw]));
  return KINDS.map(({ kind, title, meaning }) => {
    const problems = props.problems.filter((problem) => problem.kind === kind);
    if (!problems.length) return null;
    return (
      <section key={kind} className="group" aria-labelledby={kind}>
        <h3 id={kind}>{title}</h3>
        <p className="measure">{meaning}</p>
        <ul className="citations">
          {problems.map((problem, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: the problems never move
            <li key={index}>
              <p className="printed">{problem.text}</p>
              {kind === "duplicate" && (
                <p className="printed">{printed.get(problem.reference_ids[0] ?? "")}</p>
              )}
              {problem.context && <p className="soft">… {problem.context} …</p>}
            </li>
          ))}
        </ul>
      </section>
    );
  });
}
