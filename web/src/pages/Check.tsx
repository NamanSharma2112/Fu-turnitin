import { post } from "../api/client.ts";
import type { CheckOut, ProjectOut, ReportOut, RevisionOut } from "../api/types.ts";
import { useAction, useLoaded } from "../lib/hooks.ts";
import { count } from "../lib/words.ts";
import { WhatWasRead } from "./Read.tsx";
import { Report } from "./Report.tsx";

interface Props {
  draft: RevisionOut;
  project: ProjectOut;
  onChanged: () => void;
}

/** One draft, wherever it is between being uploaded and having its report. */
export function CheckView({ draft, project, onChanged }: Props) {
  const { check } = draft;
  if (draft.state === "reading") {
    return (
      <section role="status">
        <h2>Reading {draft.file_name}</h2>
        <progress aria-label="Reading the file" />
      </section>
    );
  }
  if (draft.state === "unreadable") {
    return (
      <section>
        <h2>This file couldn’t be read</h2>
        <p role="alert" className="problem measure">
          {draft.problem}
        </p>
        <p>Fix the file and upload it as the next draft.</p>
      </section>
    );
  }
  if (!check) {
    return (
      <>
        <Start draft={draft} project={project} onChanged={onChanged} />
        <WhatWasRead draft={draft} project={project} />
      </>
    );
  }
  if (check.state === "done") return <FinishedCheck draft={draft} project={project} onChanged={onChanged} />;
  if (check.state === "failed") {
    return (
      <section>
        <h2>The check didn’t finish</h2>
        <p role="alert" className="problem measure">
          {check.problem}
        </p>
        <StartButton draft={draft} project={project} onChanged={onChanged} label="Check again" />
      </section>
    );
  }
  return <Underway check={check} />;
}

function Start({ draft, project, onChanged }: Props) {
  if (draft.references === 0) {
    return (
      <section>
        <h2>No references were found</h2>
        <p className="measure">
          In a Word file, the list needs a heading of its own, such as “References” or “Bibliography”. You can
          also export the list from your reference manager as a BibTeX or RIS file and upload that.
        </p>
      </section>
    );
  }
  return (
    <section className="start">
      <div>
        <h2>Ready to check</h2>
        <p className="measure">
          The text of your {count(draft.references, "reference")} goes to OpenAlex, Crossref, DataCite and
          doi.org, which are public databases of publications. Nothing else from your file leaves this server.
        </p>
      </div>
      <StartButton
        draft={draft}
        project={project}
        onChanged={onChanged}
        label={`Check ${count(draft.references, "reference")}`}
      />
    </section>
  );
}

function StartButton({
  draft,
  project,
  onChanged,
  label,
  second,
}: Props & { label: string; second?: boolean }) {
  const { busy, problem, run } = useAction();
  const start = async () => {
    await post(`/projects/${project.id}/checks`, { revision_id: draft.id });
    onChanged();
  };
  return (
    <div>
      <button type="button" className={second ? "second" : ""} disabled={busy} onClick={() => run(start)}>
        {label}
      </button>
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
    </div>
  );
}

function Underway({ check }: { check: CheckOut }) {
  const waiting = check.state === "waiting" && check.ahead > 0;
  return (
    <section>
      <h2>{waiting ? "Waiting to start" : `Checking ${count(check.total, "reference")}`}</h2>
      <progress aria-label="References finished" max={check.total} value={check.done} />
      <p role="status">
        {waiting
          ? `${count(check.ahead, "other check")} on this server ${check.ahead === 1 ? "goes" : "go"} first.`
          : `${check.done} of ${check.total} finished`}
      </p>
      <p className="soft measure">
        The last few take the longest, because every database is searched for them, one search at a time. You
        can close this page. The check goes on without it.
      </p>
    </section>
  );
}

function FinishedCheck({ draft, project, onChanged }: Props) {
  const { data, problem, change } = useLoaded<ReportOut>(`/checks/${draft.check?.id}/report`);
  if (problem) return <p role="alert">{problem.message}</p>;
  if (!data) return <p className="loading">Loading…</p>;
  return (
    <Report report={data} project={project.id} onChanged={change}>
      <StartButton draft={draft} project={project} onChanged={onChanged} label="Check again" second />
    </Report>
  );
}
