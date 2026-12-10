// The copy record and its rules. The laptop side (store.py, pins.py, clipboard.py) follows the same rules.

export type Device = "phone" | "laptop";

export interface Copy {
  id: string;
  text: string;
  copied_at: string; // ISO-8601 UTC, ends in "Z"
  device: Device;
  pinned: boolean;
}

export type Skipped = "one-time code" | "empty" | "not text";

export const CLEAR_AFTER_MS = 8 * 60 * 60 * 1000; // copies clear after 8 hours unless pinned
export const ROW_SIZE = 3;

// pinnedAt: when each copy was pinned (ms). A pinned copy with no entry counts as pinned when it was copied.
export type PinTimes = Record<string, number>;

const ms = (c: Copy) => Date.parse(c.copied_at);

export const MAX_TEXT = 100_000;

// One rule, the same in store.py: a lone 4 to 8 digit string, or a short text (120 characters at most) that has one of the
// words code, otp, passcode, pin, verification and a 4 to 8 digit number, in any order ("G-482913 is your Google
// verification code"). A zip, postal, area or country code is not a one-time code.
export function isOneTimeCode(text: string): boolean {
  const t = text.trim();
  if (/^\d{4,8}$/.test(t)) return true;
  if (t.length > 120) return false;
  const words = t.replace(/\b(zip|postal|area|country)\s+code\b/gi, " ");
  return /\b(code|otp|passcode|pin|verification)\b/i.test(words) && /\b\d{4,8}\b/.test(words);
}

// Why a copy is not saved, or null when it is. Only text and links are saved: no images, no one-time codes.
export function skipReason(text: unknown): Skipped | null {
  if (typeof text !== "string" || text.includes("\u0000") || text.length > MAX_TEXT) return "not text";
  if (text.trim() === "") return "empty";
  if (isOneTimeCode(text)) return "one-time code";
  return null;
}

// Pinned first (newest pin first), then the rest newest first.
export function orderCopies(copies: Copy[], pinTimes: PinTimes = {}): Copy[] {
  const pinMs = (c: Copy) => pinTimes[c.id] ?? ms(c);
  return copies
    .map((c, i) => ({ c, i }))
    .sort((a, b) => {
      if (a.c.pinned !== b.c.pinned) return a.c.pinned ? -1 : 1;
      const d = a.c.pinned ? pinMs(b.c) - pinMs(a.c) : ms(b.c) - ms(a.c);
      return d !== 0 ? d : a.i - b.i;
    })
    .map((x) => x.c);
}

// What the keyboard row shows: pinned copies first, then the latest copies, three chips in all.
export function rowOf(copies: Copy[], pinTimes: PinTimes = {}, n: number = ROW_SIZE): Copy[] {
  return orderCopies(copies, pinTimes).slice(0, n);
}

// Copies older than 8 hours are gone, unless pinned.
export function clearExpired(copies: Copy[], now: Date): Copy[] {
  return copies.filter((c) => c.pinned || now.getTime() - ms(c) < CLEAR_AFTER_MS);
}

export interface AddResult {
  copies: Copy[];
  copy?: Copy;
  skipped?: Skipped;
}

let counter = 0;
export function newId(now: Date): string {
  counter += 1;
  return `c${now.getTime().toString(36)}${counter.toString(36)}`;
}

// Save a copy. Copying the same text again moves it up to now and keeps its pin.
export function addCopy(copies: Copy[], text: unknown, device: Device, now: Date): AddResult {
  const skipped = skipReason(text);
  if (skipped) return { copies, skipped };
  const body = (text as string).trim();
  const stamp = now.toISOString().replace(/\.\d+Z$/, "Z");
  const same = copies.find((c) => c.text === body);
  if (same) {
    const copy = { ...same, copied_at: stamp, device };
    return { copies: [copy, ...copies.filter((c) => c !== same)], copy };
  }
  const copy: Copy = { id: newId(now), text: body, copied_at: stamp, device, pinned: false };
  return { copies: [copy, ...copies], copy };
}

export function setPinned(copies: Copy[], id: string, pinned: boolean): Copy[] {
  return copies.map((c) => (c.id === id ? { ...c, pinned } : c));
}

// "Just now", "12 min ago", "3 h ago", then the day and time.
export function formatWhen(iso: string, now: Date): string {
  const diff = now.getTime() - Date.parse(iso);
  const min = Math.floor(diff / 60000);
  if (min < 1) return "Just now";
  if (min < 60) return `${min} min ago`;
  if (min < 24 * 60 && diff < CLEAR_AFTER_MS) return `${Math.floor(min / 60)} h ago`;
  const d = new Date(iso);
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  const days = Math.floor((startOfDay(now) - startOfDay(d)) / 86400000);
  if (days <= 0) return time;
  if (days === 1) return `Yesterday, ${time}`;
  return `${d.toLocaleDateString("en-US", { weekday: "short" })}, ${time}`;
}

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

// A shorter label for a chip: a link shows its site and path, without https:// and any subdomain.
export function chipLabel(text: string): string {
  const m = text.match(/^https?:\/\/([^/\s]+)(\/\S*)?$/);
  if (!m) return text;
  const host = m[1].split(".").slice(-2).join(".");
  return host + (m[2] && m[2] !== "/" ? m[2] : "");
}

const ago = (now: Date, minutes: number) =>
  new Date(now.getTime() - minutes * 60000).toISOString().replace(/\.\d+Z$/, "Z");

// Made-up sample copies for the opening screen, dated from "now".
export function sampleCopies(now: Date): Copy[] {
  return [
    { id: "s1", text: "https://relate.devpost.com/rules", copied_at: ago(now, 6), device: "laptop", pinned: false },
    { id: "s2", text: "Dinner at 7? I booked a table for four", copied_at: ago(now, 38), device: "phone", pinned: false },
    { id: "s3", text: "Gate 14, boarding 6:40 PM", copied_at: ago(now, 130), device: "phone", pinned: false },
    { id: "s4", text: "1Z 999 AA1 01 2345 6784", copied_at: ago(now, 215), device: "laptop", pinned: false },
    { id: "s5", text: "742 Alder Lane, Palo Alto, CA 94301", copied_at: ago(now, 26 * 60), device: "phone", pinned: true },
  ];
}

// A copy that arrives from the other device keeps its own id. Same rules: skipped codes, same text moves up.
export function receiveCopy(copies: Copy[], record: Copy): AddResult {
  const skipped = skipReason(record.text);
  if (skipped) return { copies, skipped };
  if (copies.some((c) => c.id === record.id)) return { copies };
  const text = record.text.trim();
  const same = copies.find((c) => c.text === text);
  const rest = copies.filter((c) => c !== same);
  const copy = { ...record, text, pinned: record.pinned || (same?.pinned ?? false) };
  return { copies: [copy, ...rest], copy };
}
