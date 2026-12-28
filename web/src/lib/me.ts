import { createContext, use } from "react";
import type { MeOut } from "../api/types.ts";

export const Me = createContext<MeOut | null>(null);

export function useMe(): MeOut {
  const me = use(Me);
  if (!me) throw new Error("Only for pages behind the sign-in");
  return me;
}
