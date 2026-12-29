import { type ReactNode, useRef, useState } from "react";
import type { ReportOut, ResultOut } from "../api/types.ts";
import { GROUPS, type Group, groupOf, LABELS, MEANING, notedFirst, TO_DO, type View } from "../lib/report.ts";
import { count, date } from "../lib/words.ts";
import { CitationProblems } from "../parts/CitationProblems.tsx";
import { Entry } from "../parts/Entry.tsx";
import { Icon } from "../parts/Icon.tsx";

interface Props {
  report: ReportOut;
  project: string;
  onChanged: (how: (report: ReportOut) => ReportOut) => void;
  children: ReactNode; // the button to check again
}

export function Report({ report, project, onChanged, children }: Props) {
  const { results, citation_problems, notes, check } = report;
  const groups = Map.groupBy(results, groupOf);
  const left = TO_DO.reduce((sum, group) => sum + (groups.get(group)?.length ?? 0), 0);
  const [view, setView] = useState<View>(left || citation_problems.length ? "todo" : "verified");
  // A reference that was just checked by hand stays where it is, so the page doesn't jump and it can be undone.
  const [staying, setStaying] = useState(new Map<string, Group>());
  const list = useRef<HTMLDivElement>(null);

  function show(next: View) {
    setView(next);
    setStaying(new Map());
  }

  function update(result: ResultOut, note: ResultOut["checked_by_hand"]) {
    setStaying((old) => (old.has(result.key) ? old : new Map(old).set(result.key, groupOf(result))));
    onChanged((old) => ({
      ...old,
      results: old.results.map((one) => (one.key === result.key ? { ...one, checked_by_hand: note } : one)),
    }));
  }

  /** The strip at the top leads to the reference, wherever it is listed. */
  function goTo(result: ResultOut) {
    show(groupOf(result));
    requestAnimationFrame(() => {
      const entry = list.current?.querySelector<HTMLElement>(`#r${result.key.slice(0, 12)}`);
      entry?.scrollIntoView({ block: "center" });
      entry?.focus({ preventScroll: true });
    });
  }

  const shown: Group[] = view === "todo" ? TO_DO : view === "citations" ? [] : [view];
  const inGroup = (group: Group) => results.filter((one) => (staying.get(one.key) ?? groupOf(one)) === group);
  const withCitations = (view === "todo" || view === "citations") && citation_problems.length > 0;

  return (
    <section className="report" aria-labelledby="finding">
      <h2 id="finding">{finding(results.length, left, citation_problems.length)}</h2>
      {results.length >= 10 && <Strip results={results} onChosen={goTo} />}
      <p className="soft">
        Checked on {date(check.finished_at ?? check.created_at)}
        {check.reused > 0 && `, with ${count(check.reused, "result")} carried over from an earlier check`}
      </p>
      {notes.map((note) => (
        <p key={note} className="note measure">
          {note}
        </p>
      ))}

      <fieldset className="views">
        <legend>Show</legend>
        <ViewButton view="todo" now={view} onChosen={show} count={left + citation_problems.length}>
          Needs a look
        </ViewButton>
        {GROUPS.filter((group) => groups.has(group) || group === view).map((group) => (
          <ViewButton
            key={group}
            view={group}
            now={view}
            onChosen={show}
            count={groups.get(group)?.length ?? 0}
          >
            <Icon of={group} />
            {LABELS[group]}
          </ViewButton>
        ))}
        {citation_problems.length > 0 && (
          <ViewButton view="citations" now={view} onChosen={show} count={citation_problems.length}>
            Citations
          </ViewButton>
        )}
      </fieldset>

      <div ref={list}>
        {shown.map((group) => {
          const { entries, noted } =
            group === "verified" ? notedFirst(inGroup(group)) : { entries: inGroup(group), noted: 0 };
          if (!entries.length) return null;
          return (
            <section key={group} className="group" aria-labelledby={`group-${group}`}>
              <h3 id={`group-${group}`} className={group}>
                <Icon of={group} />
                {LABELS[group]}
              </h3>
              <p className="measure">
                {MEANING[group]}
                {noted > 0 && ` The first ${noted === 1 ? "one has" : `${noted} have`} a note.`}
              </p>
              {entries.map((result) => (
                <Entry
                  key={result.key}
                  result={result}
                  project={project}
                  onNoted={(note) => update(result, note)}
                />
              ))}
            </section>
          );
        })}
        {withCitations && <CitationProblems problems={citation_problems} results={results} />}
        {view === "todo" && !left && !withCitations && staying.size === 0 && (
          <p>Nothing is left to look at in this draft.</p>
        )}
      </div>

      <footer className="limits measure">
        <h3>What this report can’t tell you</h3>
        <ul>
          <li>
            “Couldn’t verify” doesn’t mean a reference is fake. Many books, reports and regional journals
            aren’t in these databases.
          </li>
          <li>
            “Verified” means the work exists and the details agree. It doesn’t mean the work supports your
            point.
          </li>
          <li>
            Only references are checked. Your text isn’t compared with other sources, so this says nothing
            about what Turnitin or another checker will report.
          </li>
        </ul>
        {children}
      </footer>
    </section>
  );
}

function finding(total: number, left: number, citations: number): string {
  if (!left && !citations) {
    return total === 1
      ? "The reference was found or checked"
      : `All ${total} references were found or checked`;
  }
  const parts = [
    left > 0 && `${left} of ${count(total, "reference")}`,
    citations > 0 && count(citations, "problem with citations", "problems with citations"),
  ].filter(Boolean);
  const one = left + citations === 1;
  return `${parts.join(" and ")} ${one ? "needs" : "need"} a look`;
}

/** Every reference in the order of the list, so the author sees where the trouble is. For the mouse only: the same
 * is in the lists below. */
function Strip({ results, onChosen }: { results: ResultOut[]; onChosen: (result: ResultOut) => void }) {
  return (
    <div className="strip" aria-hidden="true">
      {results.map((result) => (
        <button
          key={result.key}
          type="button"
          tabIndex={-1}
          className={groupOf(result)}
          title={`${LABELS[groupOf(result)]}: ${result.reference.raw.slice(0, 90)}`}
          onClick={() => onChosen(result)}
        />
      ))}
    </div>
  );
}

function ViewButton(props: {
  view: View;
  now: View;
  count: number;
  onChosen: (view: View) => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      className={`view ${props.view}`}
      aria-pressed={props.view === props.now}
      onClick={() => props.onChosen(props.view)}
    >
      {props.children} <b>{props.count}</b>
    </button>
  );
}
