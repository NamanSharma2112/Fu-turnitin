import { type FormEvent, Fragment, useEffect, useId, useRef, useState } from "react";
import { put, remove } from "../api/client.ts";
import type { NoteOut, ResultOut, WorkRecord } from "../api/types.ts";
import { useAction } from "../lib/hooks.ts";
import { FIELDS, inWords, mark } from "../lib/report.ts";
import { date, list, times } from "../lib/words.ts";

interface Props {
  result: ResultOut;
  project: string;
  onNoted: (note: NoteOut | null) => void;
}

/** One reference as the author printed it, with what was found in the margin beside it. */
export function Entry({ result, project, onNoted }: Props) {
  const { reference, status, differences, cited_in } = result;
  return (
    <article className="entry" id={`r${result.key.slice(0, 12)}`} tabIndex={-1}>
      <p className="printed">
        {reference.label && <span className="label">[{reference.label}] </span>}
        {mark(reference.raw, differences).map((piece, index) =>
          piece.differs ? (
            // biome-ignore lint/suspicious/noArrayIndexKey: the pieces never move
            <mark key={index}>{piece.text}</mark>
          ) : (
            piece.text
          ),
        )}
      </p>
      <Margin result={result} />
      {status !== "verified" && (
        <div className="more">
          {cited_in.length > 0 && (
            <details>
              <summary>Cited {times(cited_in.length)}</summary>
              <ul>
                {cited_in.map((context, index) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: the contexts never move
                  <li key={index}>… {context} …</li>
                ))}
              </ul>
            </details>
          )}
          <ByHand result={result} project={project} onNoted={onNoted} />
        </div>
      )}
    </article>
  );
}

function Margin({ result }: { result: ResultOut }) {
  const { status, match, closest, differences, notes, searched } = result;
  return (
    <div className="margin">
      {differences.length > 0 && (
        <dl>
          {differences.map(({ field, printed, found, belongs_to }) => (
            <Fragment key={field}>
              <dt>{FIELDS[field]}</dt>
              {field === "doi" || field === "arxiv" ? (
                <dd>
                  {belongs_to ? (
                    <>
                      Belongs to another work: <Work record={belongs_to} />
                    </>
                  ) : (
                    found
                  )}
                </dd>
              ) : (
                <dd>
                  {found}
                  {printed && <span className="soft"> yours says {printed}</span>}
                </dd>
              )}
            </Fragment>
          ))}
        </dl>
      )}
      {match && (
        <p>
          Found in {match.service}: <Work record={match} />
        </p>
      )}
      {status === "unverified" && searched.length > 0 && <p>Not in {list(searched, "or")}.</p>}
      {closest && (
        <p>
          The closest work found: <Work record={closest} />
        </p>
      )}
      {notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
      {(status === "unverified" || status === "not_checked") && result.title && (
        <LookItUp title={result.title} />
      )}
    </div>
  );
}

function Work({ record }: { record: WorkRecord }) {
  const words = inWords(record);
  if (!record.url) return <cite>{words}</cite>;
  return (
    <a href={record.url} target="_blank" rel="noreferrer">
      <cite>{words}</cite>
    </a>
  );
}

function LookItUp({ title }: { title: string }) {
  const query = encodeURIComponent(title);
  return (
    <p>
      Look it up yourself in{" "}
      <a href={`https://scholar.google.com/scholar?q=${query}`} target="_blank" rel="noreferrer">
        Google Scholar
      </a>{" "}
      or{" "}
      <a href={`https://search.worldcat.org/search?q=${query}`} target="_blank" rel="noreferrer">
        WorldCat
      </a>
      .
    </p>
  );
}

function ByHand({ result, project, onNoted }: Props) {
  const [isOpen, setIsOpen] = useState(false);
  const { busy, problem, run } = useAction();
  const box = useRef<HTMLDivElement>(null);
  const wasUsed = useRef(false);
  const id = useId();
  const note = result.checked_by_hand;
  const path = `/projects/${project}/checked-by-hand/${result.key}`;

  // The button that was just used is gone now, so the keyboard goes on from whatever took its place.
  // biome-ignore lint/correctness/useExhaustiveDependencies: these are what decides which buttons there are
  useEffect(() => {
    if (wasUsed.current) box.current?.querySelector<HTMLElement>("input, button")?.focus();
  }, [isOpen, note]);

  function open(isOpen: boolean) {
    wasUsed.current = true;
    setIsOpen(isOpen);
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const note = new FormData(event.currentTarget).get("note");
    run(async () => {
      onNoted(await put<NoteOut>(path, { note }));
      open(false);
    });
  }

  const undo = async () => {
    await remove(path);
    wasUsed.current = true;
    onNoted(null);
  };

  return (
    <div ref={box}>
      {isOpen && (
        <form className="in-a-row" onSubmit={save}>
          <label htmlFor={id}>What did you find, and where?</label>
          <input
            id={id}
            name="note"
            required
            minLength={3}
            maxLength={500}
            autoComplete="off"
            defaultValue={note?.note}
          />
          <button type="submit" disabled={busy}>
            Save
          </button>
          <button type="button" className="plain" onClick={() => open(false)}>
            Cancel
          </button>
        </form>
      )}
      {!isOpen && note && (
        <>
          <p role="status">
            <b>Checked by hand</b> on {date(note.at)}: {note.note}
          </p>
          <div className="actions">
            <button type="button" className="plain" onClick={() => open(true)}>
              Change
            </button>
            <button type="button" className="plain" disabled={busy} onClick={() => run(undo)}>
              Undo
            </button>
          </div>
        </>
      )}
      {!isOpen && !note && (
        <button type="button" className="second" onClick={() => open(true)}>
          I checked this myself
        </button>
      )}
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
    </div>
  );
}
