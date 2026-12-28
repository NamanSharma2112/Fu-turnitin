import { useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router";
import { ApiError, get, messageOf, post, remember, whenSignedOut } from "./api/client.ts";
import type { MeOut } from "./api/types.ts";
import { useAction } from "./lib/hooks.ts";
import { Me } from "./lib/me.ts";
import { AccountPage } from "./pages/Account.tsx";
import { ProjectPage } from "./pages/Project.tsx";
import { ProjectsPage } from "./pages/Projects.tsx";
import { SignIn } from "./pages/SignIn.tsx";
import { Logo } from "./parts/Icon.tsx";

/** Starts every new page at its top, for the eye and for the keyboard. The views of one project count as one page. */
function useStartAtTheTop() {
  const page = useLocation().pathname.split("/").slice(0, 3).join("/");
  const before = useRef(page);
  useEffect(() => {
    if (before.current === page) return;
    before.current = page;
    window.scrollTo(0, 0);
    document.getElementById("content")?.focus({ preventScroll: true });
  }, [page]);
}

export function App() {
  const [me, setMe] = useState<MeOut | null>(); // undefined until the server has answered
  const [problem, setProblem] = useState<string>();

  const askWhoIAm = useCallback(() => {
    setProblem(undefined);
    get<MeOut>("/auth/me").then(
      (found) => setMe(remember(found)),
      (error) => {
        if (error instanceof ApiError && error.status === 401) setMe(null);
        else setProblem(messageOf(error));
      },
    );
  }, []);

  useStartAtTheTop();
  useEffect(() => {
    whenSignedOut(() => setMe(null));
    askWhoIAm();
  }, [askWhoIAm]);

  if (problem) {
    return (
      <main className="page">
        <h1>Thesis Checker</h1>
        <p role="alert">{problem}</p>
        <button type="button" onClick={askWhoIAm}>
          Try again
        </button>
      </main>
    );
  }
  if (me === undefined) return null;
  if (me === null) return <SignIn onSignedIn={(found) => setMe(remember(found))} />;
  return (
    <Me value={me}>
      <a className="skip" href="#content">
        Skip to the content
      </a>
      <Header onSignedOut={() => setMe(null)} />
      <main className="page" id="content" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<ProjectsPage />} />
          <Route path="/projects/:projectId/:view?" element={<ProjectPage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route path="*" element={<Nothing />} />
        </Routes>
      </main>
    </Me>
  );
}

function Header({ onSignedOut }: { onSignedOut: () => void }) {
  const { busy, problem, run } = useAction();
  const signOut = async () => {
    await post("/auth/logout");
    onSignedOut();
  };
  return (
    <header className="cover-strip">
      <div className="cover-strip-inside">
        <Link to="/" className="brand">
          <Logo />
          Thesis Checker
        </Link>
        <nav aria-label="Main">
          <NavLink to="/" end>
            Projects
          </NavLink>
          <NavLink to="/account">Account</NavLink>
        </nav>
        <button type="button" className="on-cloth" disabled={busy} onClick={() => run(signOut)}>
          Sign out
        </button>
      </div>
      {problem && (
        <p role="alert" className="cover-strip-inside">
          {problem}
        </p>
      )}
    </header>
  );
}

function Nothing() {
  return (
    <>
      <title>Not found · Thesis Checker</title>
      <h1>There is nothing here</h1>
      <p>
        The address may be mistyped, or the project was deleted. <Link to="/">Go to your projects</Link>
      </p>
    </>
  );
}
