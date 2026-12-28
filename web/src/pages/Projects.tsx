import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { post } from "../api/client.ts";
import type { ProjectOut, ProjectSummary } from "../api/types.ts";
import { useAction, useLoaded } from "../lib/hooks.ts";
import { progressOf } from "../lib/report.ts";
import { date } from "../lib/words.ts";

const isMoving = ({ latest }: ProjectSummary) =>
  latest?.state === "reading" || latest?.check?.state === "waiting" || latest?.check?.state === "running";
const whileMoving = (projects: ProjectSummary[]) => (projects.some(isMoving) ? 3000 : 0);

export function ProjectsPage() {
  const { data: projects, problem } = useLoaded<ProjectSummary[]>("/projects", whileMoving);
  return (
    <>
      <title>Projects · Thesis Checker</title>
      <h1>Your projects</h1>
      {problem && (
        <p role="alert" className="problem">
          {problem.message}
        </p>
      )}
      {projects && projects.length > 0 && (
        <ul className="projects">
          {projects.map((project) => (
            <li key={project.id}>
              <Link to={`/projects/${project.id}`}>{project.title}</Link>
              <span>{progressOf(project.latest)}</span>
              <span className="soft">
                {project.latest
                  ? `Draft ${project.latest.number}, ${date(project.latest.uploaded_at)}`
                  : `Started ${date(project.created_at)}`}
              </span>
            </li>
          ))}
        </ul>
      )}
      {projects && <NewProject first={projects.length === 0} />}
    </>
  );
}

function NewProject({ first }: { first: boolean }) {
  const navigate = useNavigate();
  const { busy, problem, run } = useAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const title = new FormData(event.currentTarget).get("title");
    run(async () => {
      const project = await post<ProjectOut>("/projects", { title });
      navigate(`/projects/${project.id}`);
    });
  }

  return (
    <section className="new-project">
      <h2>{first ? "Start your first project" : "New project"}</h2>
      {first && (
        <ol className="steps">
          <li>Upload your thesis, or just its reference list.</li>
          <li>Look over what was read from the file. Nothing has been sent anywhere yet.</li>
          <li>Start the check. Each reference is looked up in public databases of publications.</li>
        </ol>
      )}
      <form className="in-a-row" onSubmit={submit}>
        <label htmlFor="title">Title of the thesis or paper</label>
        <input id="title" name="title" required maxLength={300} autoComplete="off" />
        <button type="submit" disabled={busy}>
          Create project
        </button>
      </form>
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
    </section>
  );
}
