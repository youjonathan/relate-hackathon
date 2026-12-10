import {
  addCopy,
  chipLabel,
  clearExpired,
  Copy,
  formatWhen,
  isOneTimeCode,
  orderCopies,
  receiveCopy,
  rowOf,
  sampleCopies,
  setPinned,
  skipReason,
} from "../src/copies";

const NOW = new Date("2026-12-10T18:00:00Z");
const at = (minutes: number) => new Date(NOW.getTime() - minutes * 60000).toISOString().replace(/\.\d+Z$/, "Z");
const rec = (id: string, minutes: number, pinned = false, device: "phone" | "laptop" = "phone"): Copy => ({
  id,
  text: `text ${id}`,
  copied_at: at(minutes),
  device,
  pinned,
});

test("order: pinned first, newest pin first, then newest first", () => {
  const cs = [rec("a", 5), rec("b", 50, true), rec("c", 20), rec("d", 90, true)];
  expect(orderCopies(cs).map((c) => c.id)).toEqual(["b", "d", "a", "c"]);
  // an explicit pin time beats the copy time
  expect(orderCopies(cs, { d: 1000, b: 10 }).map((c) => c.id)).toEqual(["d", "b", "a", "c"]);
});

test("the row shows pinned first, then the latest, three chips", () => {
  const cs = [rec("a", 5), rec("b", 50, true), rec("c", 20), rec("d", 3)];
  expect(rowOf(cs).map((c) => c.id)).toEqual(["b", "d", "a"]);
  expect(rowOf(cs, {}, 2)).toHaveLength(2);
});

test("one-time codes and non-text are not saved", () => {
  expect(isOneTimeCode("482913")).toBe(true);
  expect(isOneTimeCode("Your code is 482913")).toBe(true);
  expect(isOneTimeCode("123")).toBe(false);
  expect(isOneTimeCode("Gate 14, boarding 6:40 PM")).toBe(false);
  expect(skipReason("   ")).toBe("empty");
  expect(skipReason(null)).toBe("not text");
  expect(skipReason({ image: true })).toBe("not text");
  expect(skipReason("Your code is 482913")).toBe("one-time code");
  expect(skipReason("https://relate.devpost.com/rules")).toBeNull();
  const r = addCopy([], "482913", "phone", NOW);
  expect(r.skipped).toBe("one-time code");
  expect(r.copies).toEqual([]);
});

test("copies clear after 8 hours unless pinned", () => {
  const cs = [rec("new", 479), rec("old", 481), rec("oldpin", 5000, true)];
  expect(clearExpired(cs, NOW).map((c) => c.id)).toEqual(["new", "oldpin"]);
});

test("adding a copy puts it first; the same text again moves up and keeps its pin", () => {
  const first = addCopy([], "Hello there", "laptop", NOW);
  expect(first.copy).toMatchObject({ text: "Hello there", device: "laptop", pinned: false, copied_at: "2026-12-10T18:00:00Z" });
  const pinned = setPinned(first.copies, first.copy!.id, true);
  const again = addCopy(pinned, "Hello there", "phone", new Date(NOW.getTime() + 60000));
  expect(again.copies).toHaveLength(1);
  expect(again.copies[0]).toMatchObject({ pinned: true, device: "phone", copied_at: "2026-12-10T18:01:00Z" });
});

test("receiving a laptop copy keeps its id and skips repeats and codes", () => {
  const laptop = rec("L1", 0, false, "laptop");
  const r = receiveCopy([rec("a", 5)], laptop);
  expect(r.copies.map((c) => c.id)).toEqual(["L1", "a"]);
  expect(receiveCopy(r.copies, laptop).copies).toHaveLength(2);
  expect(receiveCopy(r.copies, { ...laptop, id: "L2", text: "991234" }).skipped).toBe("one-time code");
});

test("when and where labels", () => {
  expect(formatWhen(at(0), NOW)).toBe("Just now");
  expect(formatWhen(at(12), NOW)).toBe("12 min ago");
  expect(formatWhen(at(130), NOW)).toBe("2 h ago");
});

test("chip label shows a link's site and path", () => {
  expect(chipLabel("https://relate.devpost.com/rules")).toBe("devpost.com/rules");
  expect(chipLabel("Gate 14")).toBe("Gate 14");
});

test("sample copies: pinned address first, nothing is a code", () => {
  const cs = sampleCopies(NOW);
  expect(orderCopies(cs)[0].text).toBe("742 Alder Lane, Palo Alto, CA 94301");
  expect(cs.every((c) => skipReason(c.text) === null)).toBe(true);
  expect(clearExpired(cs, NOW)).toHaveLength(cs.length);
});
