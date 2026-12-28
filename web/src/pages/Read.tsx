import type { ExtractedOut, ProjectOut, RevisionOut } from "../api/types.ts";
import { useLoaded } from "../lib/hooks.ts";
import { count, times } from "../lib/words.ts";

/** What was read from the file, so the author can see whether the reader got it right. */
export function ReadView({ draft, project }: { draft: RevisionOut; project: ProjectOut }) {
  if (draft.state === "reading") return <p role="status">The file is still being read.</p>;
  if (draft.state === "unreadable") return <p role="alert">{draft.problem}</p>;
  return <WhatWasRead draft={draft} project={project} />;
}

export function WhatWasRead({ draft, project }: { draft: RevisionOut; project: ProjectOut }) {
  const { data, problem } = useLoaded<ExtractedOut>(`/projects/${project.id}/revisions/${draft.id}`);
  if (problem) return <p role="alert">{problem.message}</p>;
  if (!data) return <p className="loading">Loading…</p>;
  const { references, citations, notes } = data.document;
  const cited = new Map<string, number>();
  for (const id of citations.flatMap((citation) => citation.reference_ids))
    cited.set(id, (cited.get(id) ?? 0) + 1);

  return (
    <section aria-labelledby="what-was-read">
      <h2 id="what-was-read">
        {count(references.length, "reference")}
        {citations.length > 0 && ` and ${count(citations.length, "citation")}`} in {draft.file_name}
      </h2>
      <p className="measure">
        Look this over. If entries are missing, cut in two or run together, the results will be wrong for
        them.
      </p>
      {notes.map((note) => (
        <p key={note} className="note measure">
          {note}
        </p>
      ))}
      <ol className="as-read">
        {references.map((reference) => (
          <li key={reference.id}>
            <p className="printed">
              {reference.label && <span className="label">[{reference.label}] </span>}
              {reference.raw}
            </p>
            {citations.length > 0 && (
              <p className="soft">
                {cited.has(reference.id) ? `Cited ${times(cited.get(reference.id) ?? 0)}` : "Never cited"}
              </p>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
