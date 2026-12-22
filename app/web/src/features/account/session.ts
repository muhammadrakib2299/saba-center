/**
 * Who is signed in, and what they may do — read from the session the shell already polls.
 *
 * The browser reads permissions only to decide what to *draw*: a rail item, a button, a
 * tab. Every route that matters checks again on the server, so a hidden control is a
 * courtesy and a shown one is not a grant. A vault-key-only session (an installation nobody
 * has claimed yet) reports no user and may do everything, exactly as it always could.
 */

import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Session, User } from "../../api/client";

export function useSession() {
  return useQuery({ queryKey: ["session"], queryFn: api.session, refetchInterval: 30_000 });
}

export type Can = (key: string) => boolean;

export function permissionsOf(session: Session | undefined): Can {
  if (!session?.authenticated) return () => false;
  const user = session.user;
  if (!user) return () => true; // the vault-key-only session may do everything
  const held = new Set(user.permissions);
  return (key: string) => held.has(key);
}

export function useCan(): { can: Can; user: User | null; session: Session | undefined } {
  const session = useSession();
  return { can: permissionsOf(session.data), user: session.data?.user ?? null, session: session.data };
}

/** Two letters for a person with no picture. */
/** The copy on a server (D125): what needs the Windows PC is not offered (`onAServer.ts`). */
export function useOnAServer(): boolean {
  return useSession().data?.on_a_server === true;
}

/** The installed app (D237): what is `start.bat`'s is not offered (`onAServer.ts`). */
export function useInstalledApp(): boolean {
  return useSession().data?.installed_app === true;
}

/** Local mode (D261): the sign-in server gives no answer, and this PC checks its own sign-ins. */
export function useLocalMode(): boolean {
  return useSession().data?.local_mode === true;
}

export function initialsOf(user: { username: string; full_name?: string }): string {
  const source = (user.full_name || "").trim() || user.username;
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  return source.slice(0, 2).toUpperCase();
}

export const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
  operator: "Operator",
};

export const ROLE_TONE: Record<string, "accent" | "info" | "neutral"> = {
  owner: "accent",
  admin: "info",
  member: "neutral",
  operator: "accent",
};
