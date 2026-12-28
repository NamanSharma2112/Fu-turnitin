import { type ReactNode, useId, useLayoutEffect, useRef } from "react";

/** A box in front of the page. The browser keeps the keyboard inside it and closes it with Escape. */
export function Dialog(props: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  useLayoutEffect(() => {
    const box = dialog.current;
    box?.showModal();
    return () => box?.close(); // while it's still on the page, so the keyboard goes back to where it was
  }, []);
  const closed = () => {
    if (!dialog.current?.open) props.onClose();
  };
  return (
    <dialog ref={dialog} aria-labelledby={title} onClose={closed}>
      <h2 id={title}>{props.title}</h2>
      {props.children}
    </dialog>
  );
}
