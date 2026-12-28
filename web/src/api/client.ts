// Talks to the server. The session cookie is out of reach for scripts; this only adds the CSRF token.
import type { MeOut } from "./types.ts";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let me: MeOut | undefined;
let signedOut = () => {};

export function remember(found: MeOut): MeOut {
  me = found;
  return found;
}

/** Called when the server no longer knows this browser. */
export function whenSignedOut(callback: () => void) {
  signedOut = callback;
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = {};
  if (method !== "GET" && me) headers["X-CSRF-Token"] = me.csrf_token;
  const isFile = body instanceof File;
  // The name goes in a header because addresses end up in logs.
  if (isFile) headers["X-File-Name"] = encodeURIComponent(body.name);
  else if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    return await fetch(`/api${path}`, { method, headers, body: isFile ? body : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "The server can’t be reached. Check your connection and try again.");
  }
}

/** After signing in again in another tab, the token this tab knows is out of date. */
async function hasNewToken(): Promise<boolean> {
  const before = me;
  const answer = await send("GET", "/auth/me");
  if (!before || !answer.ok) return false;
  const found: MeOut = await answer.json();
  if (found.email !== before.email || found.csrf_token === before.csrf_token) return false;
  remember(found);
  return true;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let answer = await send(method, path, body);
  if (answer.status === 403 && (await hasNewToken())) answer = await send(method, path, body);
  if (answer.ok) return answer.status === 204 ? (undefined as T) : answer.json();
  if (answer.status === 401 && path !== "/auth/login") signedOut();
  const detail = await answer.json().then(
    (problem) => problem.detail,
    () => undefined,
  );
  throw new ApiError(
    answer.status,
    typeof detail === "string" ? detail : "Something went wrong on the server.",
  );
}

export const get = <T>(path: string) => request<T>("GET", path);
export const post = <T>(path: string, body?: unknown) => request<T>("POST", path, body);
export const put = <T>(path: string, body: unknown) => request<T>("PUT", path, body);
export const patch = (path: string, body: unknown) => request<void>("PATCH", path, body);
export const remove = (path: string) => request<void>("DELETE", path);

export function messageOf(problem: unknown): string {
  if (problem instanceof ApiError) return problem.message;
  console.error(problem);
  return "Something went wrong. Reload the page and try again.";
}
