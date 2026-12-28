import { type FormEvent, useState } from "react";
import { Link, NavLink, useNavigate, useParams, useSearchParams } from "react-router";
import { patch, remove } from "../api/client.ts";
import type { ProjectOut, RevisionOut } from "../api/types.ts";
import { useAction, useLoaded } from "../lib/hooks.ts";
import { count, date } from "../lib/words.ts";
import { Dialog } from "../parts/Dialog.tsx";
import { Uploader } from "../parts/Uploader.tsx";
import { CheckView } from "./Check.tsx";
import { ReadView } from "./Read.tsx";
import { SentView } from "./Sent.tsx";

function whileMoving({ revisions }: ProjectOut): number {
  if (revisions.some((draft) => draft.state === "reading")) return 1000;
  return revisions.some(({ check }) => check?.state === "waiting" || check?.state === "running") ? 2000 : 0;
}

export function ProjectPage() {
  const { projectId = "", view = "" } = useParams();
  const [query] = useSearchParams();
  const { data: project, problem, reload } = useLoaded<ProjectOut>(`/projects/${projectId}`, whileMoving);

  if (!project) {
    return problem ? (
      <>
        <title>Thesis Checker</title>
        <h1>This project can’t be shown</h1>
        <p role="alert">{problem.message}</p>
        <Link to="/">Go to your projects</Link>
      </>
    ) : (
      <p className="loading">Loading…</p>
    );
  }

  const asked = Number(query.get("draft"));
  const draft = project.revisions.find(({ number }) => number === asked) ?? project.revisions[0];
  const isLatest = draft === project.revisions[0];
  const suffix = isLatest || !draft ? "" : `?draft=${draft.number}`;
  const base = `/projects/${project.id}`;

  return (
    <>
      <title>{`${project.title} · Thesis Checker`}</title>
      <ProjectHead project={project} draft={draft} onChanged={reload} />
      {draft && (
        <nav className="tabs" aria-label="This project">
          <NavLink to={base + suffix} end>
            References
          </NavLink>
          <NavLink to={`${base}/read${suffix}`}>What was read</NavLink>
          <NavLink to={`${base}/sent${suffix}`}>What was sent</NavLink>
        </nav>
      )}
      {!draft && <Uploader project={project.id} first onUploaded={reload} />}
      {draft && view === "" && (
        <CheckView key={draft.id} draft={draft} project={project} onChanged={reload} />
      )}
      {draft && view === "read" && <ReadView key={draft.id} draft={draft} project={project} />}
      {draft && view === "sent" && <SentView project={project} />}
    </>
  );
}

type Box = "rename" | "delete" | "upload" | "delete draft";

function ProjectHead(props: { project: ProjectOut; draft?: RevisionOut; onChanged: () => void }) {
  const { project, draft, onChanged } = props;
  const [box, setBox] = useState<Box>();
  const navigate = useNavigate();
  const close = () => setBox(undefined);

  return (
    <div className="project-head">
      <h1>{project.title}</h1>
      <div className="actions">
        <button type="button" className="plain" onClick={() => setBox("rename")}>
          Rename
        </button>
        <button type="button" className="plain" onClick={() => setBox("delete")}>
          Delete project
        </button>
      </div>
      {draft && (
        <div className="draft">
          <DraftPicker project={project} draft={draft} />
          <button type="button" className="plain" onClick={() => setBox("delete draft")}>
            Delete this draft
          </button>
          <button type="button" className="second" onClick={() => setBox("upload")}>
            Upload the next draft
          </button>
        </div>
      )}
      {box === "rename" && (
        <Rename
          project={project}
          onClose={close}
          onDone={() => {
            close();
            onChanged();
          }}
        />
      )}
      {box === "delete" && (
        <Delete
          title="Delete this project?"
          path={`/projects/${project.id}`}
          onClose={close}
          onDone={() => navigate("/", { replace: true })}
        >
          “{project.title}” is deleted for good, with {count(project.revisions.length, "draft")}, every
          result, your notes, and the log of what was sent.
        </Delete>
      )}
      {box === "delete draft" && draft && (
        <Delete
          title={`Delete draft ${draft.number}?`}
          path={`/projects/${project.id}/revisions/${draft.id}`}
          onClose={close}
          onDone={() => {
            close();
            navigate(`/projects/${project.id}`, { replace: true });
            onChanged();
          }}
        >
          “{draft.file_name}” and its results are deleted for good. Your other drafts stay.
        </Delete>
      )}
      {box === "upload" && (
        <Dialog title={`Upload draft ${(project.revisions[0]?.number ?? 0) + 1}`} onClose={close}>
          <Uploader
            project={project.id}
            first={false}
            onUploaded={() => {
              close();
              navigate(`/projects/${project.id}`);
              onChanged();
            }}
          />
          <button type="button" className="plain" onClick={close}>
            Cancel
          </button>
        </Dialog>
      )}
    </div>
  );
}

function DraftPicker({ project, draft }: { project: ProjectOut; draft: RevisionOut }) {
  const [, setQuery] = useSearchParams();
  const about = ({ number, file_name, uploaded_at }: RevisionOut) =>
    `Draft ${number}: ${file_name}, ${date(uploaded_at)}`;
  if (project.revisions.length === 1) return <p>{about(draft)}</p>;
  return (
    <select
      aria-label="Draft"
      value={draft.number}
      onChange={(event) => setQuery({ draft: event.target.value }, { replace: true })}
    >
      {project.revisions.map((one) => (
        <option key={one.id} value={one.number}>
          {about(one)}
        </option>
      ))}
    </select>
  );
}

function Rename(props: { project: ProjectOut; onClose: () => void; onDone: () => void }) {
  const { busy, problem, run } = useAction();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const title = new FormData(event.currentTarget).get("title");
    run(async () => {
      await patch(`/projects/${props.project.id}`, { title });
      props.onDone();
    });
  }
  return (
    <Dialog title="Rename this project" onClose={props.onClose}>
      <form onSubmit={submit}>
        <label htmlFor="new-title">Title</label>
        <input id="new-title" name="title" required maxLength={300} defaultValue={props.project.title} />
        {problem && (
          <p role="alert" className="problem">
            {problem}
          </p>
        )}
        <div className="actions">
          <button type="submit" disabled={busy}>
            Save
          </button>
          <button type="button" className="plain" onClick={props.onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Delete(props: {
  title: string;
  path: string;
  onClose: () => void;
  onDone: () => void;
  children: React.ReactNode;
}) {
  const { busy, problem, run } = useAction();
  const yes = async () => {
    await remove(props.path);
    props.onDone();
  };
  return (
    <Dialog title={props.title} onClose={props.onClose}>
      <p>{props.children}</p>
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
      <div className="actions">
        <button type="button" className="danger" disabled={busy} onClick={() => run(yes)}>
          Delete
        </button>
        <button type="button" className="plain" onClick={props.onClose}>
          Keep it
        </button>
      </div>
    </Dialog>
  );
}
