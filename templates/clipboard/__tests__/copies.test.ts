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
  for (const code of [
    "482913 is your verification code",
    "G-482913 is your Google verification code",
    "Verification number: 482913",
    "Your code is\n482913",
    "Your PIN is 4821",
    "Your code is 482913",
    "  482913  ",
  ]) {
    expect(isOneTimeCode(code)).toBe(true);
    expect(skipReason(code)).toBe("one-time code");
  }
  for (const text of ["Zip code 94301", "Area code 650 for Palo Alto", "Pinned to the board since 2019", "Order 12345678901 shipped"]) {
    expect(skipReason(text)).toBeNull();
  }
  expect(skipReason("Your code is " + "x".repeat(120) + " 482913")).toBeNull(); // too long to be a message with a code
  expect(isOneTimeCode("Gate 14, boarding 6:40 PM")).toBe(false);
  expect(skipReason("   ")).toBe("empty");
  expect(skipReason(null)).toBe("not text");
  expect(skipReason("a\u0000b")).toBe("not text");
  expect(skipReason("x".repeat(100_001))).toBe("not text");
  expect(skipReason("x".repeat(100_000))).toBeNull();
  expect(skipReason({ image: true })).toBe("not text");
  expect(skipReason("Your code is 482913")).toBe("one-time code");
  expect(skipReason("https://relate.devpost.com/rules")).toBeNull();
  const r = addCopy([], "482913", "phone", NOW);
  expect(r.skipped).toBe("one-time code");
  expect(r.copies).toEqual([]);
});

test("copies clear after 8 hours unless pinned", () => {
  const cs = [rec("new", 479), rec("exact", 480), rec("old", 481), rec("oldpin", 5000, true)];
  expect(clearExpired(cs, NOW).map((c) => c.id)).toEqual(["new", "oldpin"]); // gone at exactly 8 hours
});

test("adding a copy puts it first; the same text again moves up and keeps its pin", () => {
  const first = addCopy([], "Hello there", "laptop", NOW);
  expect(first.copy).toMatchObject({ text: "Hello there", device: "laptop", pinned: false, copied_at: "2026-12-10T18:00:00Z" });
  const pinned = setPinned(first.copies, first.copy!.id, true);
  const again = addCopy(pinned, "Hello there", "phone", new Date(NOW.getTime() + 60000));
  expect(again.copies).toHaveLength(1);
  expect(again.copies[0]).toMatchObject({ pinned: true, device: "phone", copied_at: "2026-12-10T18:01:00Z" });
});

test("text is trimmed, and a repeat moves up as the newest instead of making a duplicate", () => {
  const a = addCopy([], "  alpha \n", "phone", NOW);
  expect(a.copy!.text).toBe("alpha");
  const b = addCopy(a.copies, "beta", "phone", new Date(NOW.getTime() + 60000));
  const again = addCopy(b.copies, "alpha", "laptop", new Date(NOW.getTime() + 120000));
  expect(again.copies.map((c) => c.text)).toEqual(["alpha", "beta"]);
  expect(again.copies[0].id).toBe(a.copy!.id);
  const got = receiveCopy(again.copies, { ...rec("L9", 0, false, "laptop"), text: " beta " });
  expect(got.copies.map((c) => c.text)).toEqual(["beta", "alpha"]);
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
