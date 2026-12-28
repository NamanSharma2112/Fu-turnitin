import { useState } from "react";
import type { OutboundPage, ProjectOut } from "../api/types.ts";
import { useLoaded } from "../lib/hooks.ts";
import { count, time } from "../lib/words.ts";

const PAGE = 100;

/** Everything that left the server for this project. */
export function SentView({ project }: { project: ProjectOut }) {
  const [offset, setOffset] = useState(0);
  const { data, problem } = useLoaded<OutboundPage>(
    `/projects/${project.id}/outbound?offset=${offset}&limit=${PAGE}`,
  );
  if (problem) return <p role="alert">{problem.message}</p>;
  if (!data) return <p className="loading">Loading…</p>;
  if (data.total === 0) {
    return (
      <section>
        <h2>Nothing has been sent</h2>
        <p className="measure">
          Once you start a check, everything sent to outside services for this project is listed here.
        </p>
      </section>
    );
  }
  return (
    <section>
      <h2>{count(data.total, "lookup")} sent to outside services</h2>
      <p className="measure">
        This is everything that was sent for this project, the latest first. It comes from your reference
        list. The text of your thesis and your account are never sent.
      </p>
      <table className="sent">
        <thead>
          <tr>
            <th scope="col">Time</th>
            <th scope="col">Service</th>
            <th scope="col">Purpose</th>
            <th scope="col">What was sent</th>
          </tr>
        </thead>
        <tbody>
          {data.entries.map((entry, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: the rows of a page never move
            <tr key={index}>
              <td>{time(entry.at)}</td>
              <td>{entry.service}</td>
              <td>{entry.purpose}</td>
              <td>{entry.content}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {data.total > PAGE && (
        <div className="actions">
          <button
            type="button"
            className="second"
            disabled={offset === 0}
            onClick={() => setOffset(offset - PAGE)}
          >
            Later
          </button>
          <span>
            {offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}
          </span>
          <button
            type="button"
            className="second"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
          >
            Earlier
          </button>
        </div>
      )}
    </section>
  );
}
