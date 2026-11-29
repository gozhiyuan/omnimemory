import { apiDelete, apiGet, apiPatch, apiPost } from './api';

/** Owner corrections (COR-01) and person labels (MEM-02). */

export const correctItemTime = (itemId: string, eventTime: string) =>
  apiPatch<{ id: string; status: string }>(`/timeline/items/${encodeURIComponent(itemId)}`, { event_time: eventTime });

export interface ContextCorrection {
  title?: string;
  summary?: string;
  keywords?: string[];
}

export const correctContext = (contextId: string, patch: ContextCorrection) =>
  apiPatch<{ id: string; status: string }>(`/timeline/contexts/${encodeURIComponent(contextId)}`, patch);

export interface Person {
  person_id: string;
  label: string;
  aliases: string[];
  note: string | null;
  external_ref: string | null;
}

export interface PersonInput {
  label: string;
  aliases: string[];
  note?: string | null;
}

export const listPeople = () => apiGet<{ people: Person[] }>('/memory/people').then((r) => r.people);
export const createPerson = (input: PersonInput) => apiPost<Person>('/memory/people', input);
export const updatePerson = (id: string, input: PersonInput) =>
  apiPatch<Person>(`/memory/people/${encodeURIComponent(id)}`, input);
export const deletePerson = (id: string) =>
  apiDelete<{ people: Person[] }>(`/memory/people/${encodeURIComponent(id)}`).then((r) => r.people);

/** Comma- or newline-separated words, trimmed, blanks and repeats dropped. */
export const splitList = (value: string): string[] => {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of value.split(/[,，\n]/)) {
    const word = part.trim();
    if (word && !seen.has(word.toLowerCase())) {
      seen.add(word.toLowerCase());
      out.push(word);
    }
  }
  return out;
};

// --- Wall-clock time in the user's time zone <-> an ISO time with offset ---

const resolveZone = (timeZone?: string) => timeZone || Intl.DateTimeFormat().resolvedOptions().timeZone;

const wallParts = (date: Date, timeZone: string) => {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).formatToParts(date);
  return Object.fromEntries(parts.map((p) => [p.type, p.value])) as Record<string, string>;
};

/** Minutes the zone is ahead of UTC at this instant (e.g. -480 for Los Angeles in winter). */
const offsetAt = (instant: number, timeZone: string) => {
  const p = wallParts(new Date(instant), timeZone);
  const asUtc = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute);
  return Math.round((asUtc - Math.floor(instant / 60000) * 60000) / 60000);
};

/** "2026-11-01T23:30" as shown in a datetime-local input, for this instant in the zone. */
export const toZonedInput = (iso: string, timeZone?: string): string => {
  const p = wallParts(new Date(iso), resolveZone(timeZone));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
};

/**
 * The wall time typed for the zone, with that zone's offset on that date:
 * "2026-11-01T23:30" in Los Angeles is "2026-11-01T23:30:00-08:00".
 */
export const fromZonedInput = (local: string, timeZone?: string, originalTime?: string): string => {
  const zone = resolveZone(timeZone);
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(local);
  if (!match) throw new Error(`Not a date and time: ${local}`);
  const [, y, mo, d, h, mi] = match;
  const wall = Date.UTC(+y, +mo - 1, +d, +h, +mi);
  const minute = 60_000;
  const day = 24 * 60 * minute;
  const offsets = [offsetAt(wall - day, zone), offsetAt(wall + day, zone)];
  const original = originalTime ? Date.parse(originalTime) : NaN;
  if (Number.isFinite(original)) {
    // Prefer the source instant's offset when the edited wall time occurs twice.
    offsets.unshift(offsetAt(original, zone));
  }
  const offset = offsets.find((candidate) => toZonedInput(new Date(wall - candidate * minute).toISOString(), zone) === local);
  if (offset === undefined) throw new RangeError('This time does not exist in the selected time zone.');
  const sign = offset < 0 ? '-' : '+';
  const abs = Math.abs(offset);
  const hh = String(Math.floor(abs / 60)).padStart(2, '0');
  const mm = String(abs % 60).padStart(2, '0');
  return `${y}-${mo}-${d}T${h}:${mi}:00${sign}${hh}:${mm}`;
};

/** The server's own explanation (FastAPI `detail`) rather than raw JSON, or the fallback. */
export const readableError = (err: unknown, fallback: string): string => {
  if (!(err instanceof Error) || !err.message) return fallback;
  try {
    const detail = JSON.parse(err.message)?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg;
  } catch {
    // Not JSON: a network or plain-text error.
  }
  return err.message;
};
