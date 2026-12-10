import { Copy } from "../src/copies";
import { createLaptopLink, RealLaptopLink, StandInLaptopLink } from "../src/laptopLink";

beforeEach(() => jest.useFakeTimers());
afterEach(() => jest.useRealTimers());

test("the stand-in sends one laptop copy on its own after opening", () => {
  const got: Copy[] = [];
  const link = new StandInLaptopLink();
  link.start((c) => got.push(c));
  jest.advanceTimersByTime(3900);
  expect(got).toHaveLength(0);
  jest.advanceTimersByTime(200);
  expect(got).toHaveLength(1);
  expect(got[0]).toMatchObject({ device: "laptop", pinned: false });
  expect(got[0].copied_at).toMatch(/Z$/);
  link.stop();
});

test("Copy on laptop adds a laptop copy after a short delay", () => {
  const got: Copy[] = [];
  const link = new StandInLaptopLink();
  link.start((c) => got.push(c));
  link.copyOnLaptop();
  jest.advanceTimersByTime(1000);
  expect(got).toHaveLength(1);
  link.copyOnLaptop();
  jest.advanceTimersByTime(1000);
  expect(got).toHaveLength(2);
  expect(got[0].text).not.toBe(got[1].text);
  expect(got[0].id).not.toBe(got[1].id);
  link.stop();
});

test("a stopped stand-in sends nothing more", () => {
  const got: Copy[] = [];
  const link = new StandInLaptopLink();
  link.start((c) => got.push(c));
  link.copyOnLaptop();
  link.stop();
  jest.advanceTimersByTime(10000);
  expect(got).toHaveLength(0);
});

test("the real link asks the laptop with the pairing code and passes on new laptop copies once", async () => {
  const calls: Array<{ url: string; method?: string; headers?: Record<string, string> }> = [];
  const records: Copy[] = [
    { id: "x1", text: "from laptop", copied_at: "2026-12-10T18:00:00Z", device: "laptop", pinned: false },
    { id: "x2", text: "from phone", copied_at: "2026-12-10T17:00:00Z", device: "phone", pinned: false },
  ];
  const fetchImpl = async (url: string, init?: any) => {
    calls.push({ url, ...init });
    return { ok: true, json: async () => ({ copies: records }) };
  };
  const link = new RealLaptopLink("192.168.1.20:8791/", " 4821 ", fetchImpl as any);
  const got: Copy[] = [];
  await link.poll((c) => got.push(c));
  await link.poll((c) => got.push(c));
  expect(got.map((c) => c.id)).toEqual(["x1"]);
  expect(calls[0].url).toBe("http://192.168.1.20:8791/copies");
  expect(calls[0].headers).toEqual({ "X-Pairing-Code": "4821" });
  await link.setPinned("x1", true);
  await link.setPinned("x1", false);
  expect(calls[2]).toMatchObject({ url: "http://192.168.1.20:8791/pins/x1", method: "POST" });
  expect(calls[3]).toMatchObject({ method: "DELETE" });
});

test("an unreachable laptop is not an error for the app", async () => {
  const link = new RealLaptopLink("10.0.0.2", "1", (async () => {
    throw new Error("offline");
  }) as any);
  await expect(link.poll(() => {})).resolves.toBeUndefined();
});

test("web gets the stand-in; a phone with no address gets no link", () => {
  expect(createLaptopLink("web")!.kind).toBe("stand-in");
  expect(createLaptopLink("ios")).toBeNull();
  expect(createLaptopLink("ios", { address: "10.0.0.2:8791", code: "1234" })!.kind).toBe("real");
});
