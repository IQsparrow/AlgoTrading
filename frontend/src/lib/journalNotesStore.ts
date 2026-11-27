/** Journal notes and tags live in this browser only (docs/22 B-06); the paper API stores none. */
export const NOTES_KEY = "algo.journal.notes.v1";

export interface TradeNote {
  note: string;
  tags: string[];
}

export type NotesMap = Record<string, TradeNote>;

export const MAX_TAGS = 8;
export const MAX_TAG_LENGTH = 24;
export const MAX_NOTE_LENGTH = 1000;

export function parseTags(text: string): string[] {
  const seen = new Set<string>();
  const tags: string[] = [];
  for (const raw of text.split(/[,;\n]/)) {
    const tag = raw.trim().slice(0, MAX_TAG_LENGTH);
    const key = tag.toLowerCase();
    if (tag === "" || seen.has(key)) continue;
    seen.add(key);
    tags.push(tag);
    if (tags.length === MAX_TAGS) break;
  }
  return tags;
}

function isNote(value: unknown): value is TradeNote {
  if (typeof value !== "object" || value === null) return false;
  const v = value as { note?: unknown; tags?: unknown };
  return typeof v.note === "string" && Array.isArray(v.tags) && v.tags.every((t) => typeof t === "string");
}

/** A corrupt or foreign value reads as no notes rather than breaking the screen. */
export function loadNotes(storage: Pick<Storage, "getItem">): NotesMap {
  try {
    const parsed: unknown = JSON.parse(storage.getItem(NOTES_KEY) ?? "{}");
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return {};
    return Object.fromEntries(Object.entries(parsed).filter(([, v]) => isNote(v)));
  } catch {
    return {};
  }
}

export function saveNotes(storage: Pick<Storage, "setItem">, notes: NotesMap): void {
  storage.setItem(NOTES_KEY, JSON.stringify(notes));
}

/** An empty note with no tags removes the entry. */
export function withNote(notes: NotesMap, key: string, value: TradeNote): NotesMap {
  const next = { ...notes };
  const note = value.note.trim().slice(0, MAX_NOTE_LENGTH);
  if (note === "" && value.tags.length === 0) delete next[key];
  else next[key] = { note, tags: value.tags };
  return next;
}
