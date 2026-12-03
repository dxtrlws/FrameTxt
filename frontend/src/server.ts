// The connected media server, for wording ("Send 6 to Jellyfin"). App sets it from /api/status on every
// render, before any page renders, so pages read it while rendering. Only one server is connected at a time,
// and connecting another reloads the status (and so every page).
import type { Status } from "./api";

export type ServerWords = {
  /** "Plex" or "Jellyfin"; "the server" when none is connected. */
  label: string;
  /** The server's own name ("Living room"), or the label. */
  name: string;
  /** Plex locks a thumbnail so its agents leave it alone; Jellyfin can't. */
  canLock: boolean;
};

let current: ServerWords = { label: "the server", name: "the server", canLock: false };

export function setServer(status: Status | null): void {
  const s = status?.server;
  current = s ? { label: s.label, name: s.name || s.label, canLock: s.can_lock } : { label: "the server", name: "the server", canLock: false };
}

export function server(): ServerWords {
  return current;
}

/** The end of a "Send …?" question: backups always, locking only where the server has it. */
export function sendNote(many: boolean): string {
  if (!current.canLock) return many ? " Each original is backed up first." : " The current thumbnail is backed up first.";
  return many ? " Each original is backed up first and each thumbnail is locked." : " The current thumbnail is backed up first and the thumbnail is locked.";
}
