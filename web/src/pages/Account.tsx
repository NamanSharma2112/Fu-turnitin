import { type FormEvent, useState } from "react";
import { post, remember } from "../api/client.ts";
import type { MeOut } from "../api/types.ts";
import { useAction } from "../lib/hooks.ts";
import { useMe } from "../lib/me.ts";

export function AccountPage() {
  const { email } = useMe();
  const [saved, setSaved] = useState(false);
  const { busy, problem, setProblem, run } = useAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const { current, fresh, again } = Object.fromEntries(new FormData(form)) as Record<string, string>;
    setSaved(false);
    if (fresh !== again) {
      setProblem("The two new passwords aren’t the same.");
      return;
    }
    run(async () => {
      remember(await post<MeOut>("/auth/password", { current, new: fresh }));
      form.reset();
      setSaved(true);
    });
  }

  return (
    <>
      <title>Account · Thesis Checker</title>
      <h1>Account</h1>
      <p>Signed in as {email}</p>
      <form className="narrow" onSubmit={submit}>
        <h2>Change your password</h2>
        <input type="hidden" name="username" autoComplete="username" value={email} />
        <label htmlFor="current">Current password</label>
        <input id="current" name="current" type="password" autoComplete="current-password" required />
        <label htmlFor="fresh">New password, at least 12 characters</label>
        <input
          id="fresh"
          name="fresh"
          type="password"
          autoComplete="new-password"
          minLength={12}
          maxLength={200}
          required
        />
        <label htmlFor="again">New password again</label>
        <input id="again" name="again" type="password" autoComplete="new-password" required />
        {problem && (
          <p role="alert" className="problem">
            {problem}
          </p>
        )}
        <button type="submit" disabled={busy}>
          Change password
        </button>
        <p role="status">{saved && "Your password is changed. Every other browser is signed out."}</p>
      </form>
    </>
  );
}
