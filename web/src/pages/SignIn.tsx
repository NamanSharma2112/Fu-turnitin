import type { FormEvent } from "react";
import { post } from "../api/client.ts";
import type { MeOut } from "../api/types.ts";
import { useAction } from "../lib/hooks.ts";
import { Logo } from "../parts/Icon.tsx";

export function SignIn({ onSignedIn }: { onSignedIn: (me: MeOut) => void }) {
  const { busy, problem, run } = useAction();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    run(async () => {
      const credentials = { email: form.get("email"), password: form.get("password") };
      onSignedIn(await post<MeOut>("/auth/login", credentials));
    });
  }

  return (
    <main className="sign-in">
      <title>Sign in · Thesis Checker</title>
      <div className="cover">
        <Logo />
        <h1>Thesis Checker</h1>
        <p>
          Find references that don’t exist, have wrong details or were retracted, before your examiners do.
        </p>
      </div>
      <form onSubmit={submit}>
        <h2>Sign in</h2>
        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="username" required />
        <label htmlFor="password">Password</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required />
        {problem && (
          <p role="alert" className="problem">
            {problem}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="soft">Accounts are made by whoever runs this server.</p>
      </form>
    </main>
  );
}
