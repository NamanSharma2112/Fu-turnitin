import { type DragEvent, useRef, useState } from "react";
import { post } from "../api/client.ts";
import { useAction } from "../lib/hooks.ts";
import { useMe } from "../lib/me.ts";
import { size } from "../lib/words.ts";

const READABLE = /\.(docx|bib|ris)$/i;

export function Uploader(props: { project: string; first: boolean; onUploaded: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [isOver, setIsOver] = useState(false);
  const { busy, problem, setProblem, run } = useAction();
  const { largest_upload } = useMe();

  function upload(file: File | undefined) {
    if (!file) return;
    if (!READABLE.test(file.name)) {
      setProblem(
        `“${file.name}” can’t be read yet. Upload a Word file (.docx), a BibTeX file (.bib) or a RIS file (.ris).`,
      );
      return;
    }
    if (file.size > largest_upload) {
      setProblem(`“${file.name}” is ${size(file.size)}. The limit is ${size(largest_upload)}.`);
      return;
    }
    run(async () => {
      await post(`/projects/${props.project}/revisions`, file);
      props.onUploaded();
    });
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setIsOver(false);
    if (!busy) upload(event.dataTransfer.files[0]);
  }

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: dropping a file is a shortcut for the button
    <div
      className="uploader"
      data-over={isOver}
      onDragOver={(event) => {
        event.preventDefault();
        setIsOver(true);
      }}
      onDragLeave={() => setIsOver(false)}
      onDrop={drop}
    >
      <p>
        {props.first
          ? "Drop your thesis here, or choose the file. Nothing is sent to other services until you start the check."
          : "Drop the new draft here, or choose the file. Only references that changed are looked up again."}
      </p>
      <button type="button" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? "Uploading…" : "Choose a file"}
      </button>
      <input
        ref={input}
        type="file"
        hidden
        aria-label="File"
        accept=".docx,.bib,.ris"
        onChange={(event) => {
          upload(event.target.files?.[0]);
          event.target.value = ""; // so that the same file can be chosen again
        }}
      />
      <p className="soft">
        Word (.docx), BibTeX (.bib) or RIS (.ris), up to {size(largest_upload)}. From a Word file, citations
        are checked against the list as well.
      </p>
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
    </div>
  );
}
