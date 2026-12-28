import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get, messageOf } from "../api/client.ts";

interface Loaded<T> {
  data?: T;
  problem?: ApiError;
  reload: () => void;
  change: (how: (data: T) => T) => void;
}

const never = () => 0;

/** Asks the server for something, and again after as many milliseconds as `again` says. 0 means no more. */
export function useLoaded<T>(path: string, again: (data: T) => number = never): Loaded<T> {
  const [state, setState] = useState<{ path: string; data?: T; problem?: ApiError }>({ path });
  const [turn, setTurn] = useState(0);
  const howLong = useRef(again);
  howLong.current = again;

  // biome-ignore lint/correctness/useExhaustiveDependencies: `turn` is there to ask again
  useEffect(() => {
    let wanted = true;
    let timer: number | undefined;
    const load = async () => {
      let wait = 0;
      try {
        const data = await get<T>(path);
        if (!wanted) return;
        setState({ path, data });
        wait = howLong.current(data);
      } catch (error) {
        if (!wanted) return;
        const problem = error instanceof ApiError ? error : new ApiError(0, messageOf(error));
        setState((old) => ({ path, data: old.path === path ? old.data : undefined, problem }));
        if (problem.status === 0 || problem.status >= 500) wait = 5000; // it may be back in a moment
      }
      if (wait) timer = window.setTimeout(load, wait);
    };
    load();
    return () => {
      wanted = false;
      window.clearTimeout(timer);
    };
  }, [path, turn]);

  const reload = useCallback(() => setTurn((old) => old + 1), []);
  const change = useCallback(
    (how: (data: T) => T) => setState((old) => (old.data ? { ...old, data: how(old.data) } : old)),
    [],
  );
  // Never what was loaded for another address.
  return state.path === path
    ? { data: state.data, problem: state.problem, reload, change }
    : { reload, change };
}

/** Runs something the author asked for, and keeps what went wrong. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const run = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setProblem(undefined);
    try {
      await action();
    } catch (error) {
      setProblem(messageOf(error));
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, problem, setProblem, run };
}
