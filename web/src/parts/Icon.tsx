import type { Group } from "../lib/report.ts";

export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 32 32" aria-hidden="true">
      <path className="logo-books" d="M5 26V9h5v17zM12 26V5h5v21z" />
      <path className="logo-new" d="m19.2 25.4 3.7-17.8 4.6 1-3.7 17.8z" />
    </svg>
  );
}

const PATHS: Record<Group, string> = {
  retracted: "M8 1.8a6.2 6.2 0 1 1 0 12.4A6.2 6.2 0 0 1 8 1.8M3.7 3.7l8.6 8.6",
  differs: "M10.6 2.4l3 3L5.6 13.4l-3.6.6.6-3.6zM9 4l3 3",
  unverified: "M5.2 5.6a2.8 2.8 0 1 1 4.2 2.5C8.5 8.7 8 9.2 8 10.3M8 13.3v.1",
  not_checked: "M8 1.8a6.2 6.2 0 1 1 0 12.4A6.2 6.2 0 0 1 8 1.8M8 4.6V8l2.4 1.6",
  by_hand: "M8 7.6A2.7 2.7 0 1 0 8 2.2a2.7 2.7 0 0 0 0 5.4M2.8 14c.3-2.9 2.3-4.3 5.2-4.3s4.9 1.4 5.2 4.3",
  verified: "M2.6 8.6l3.5 3.6 7.3-8.2",
};

export function Icon({ of }: { of: Group }) {
  return (
    <svg className="icon" viewBox="0 0 16 16" aria-hidden="true">
      <path d={PATHS[of]} />
    </svg>
  );
}
