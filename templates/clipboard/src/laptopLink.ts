// The link to the laptop. Two implementations behind one interface:
//   RealLaptopLink polls the laptop server (clipboard.py): an address and a pairing code the person types, no account.
//   StandInLaptopLink plays a pretend laptop, used in the web build.
import type { Copy } from "./copies";

export interface LaptopLink {
  readonly kind: "real" | "stand-in";
  // Calls onCopy for each copy that arrives from the laptop.
  start(onCopy: (copy: Copy) => void): void;
  stop(): void;
  setPinned(id: string, pinned: boolean): Promise<void>;
  // Stand-in only: pretend the person copied something on the laptop.
  copyOnLaptop?(): void;
}

type Fetch = (url: string, init?: { method?: string; headers?: Record<string, string> }) => Promise<{
  ok: boolean;
  json(): Promise<any>;
}>;

export class RealLaptopLink implements LaptopLink {
  readonly kind = "real";
  private seen = new Set<string>();
  private timer: ReturnType<typeof setInterval> | undefined;

  constructor(
    private address: string,
    private code: string,
    private fetchImpl: Fetch = (url, init) => fetch(url, init) as any,
    private intervalMs = 2000,
  ) {}

  private base(): string {
    const a = this.address.trim().replace(/\/+$/, "");
    return /^https?:\/\//.test(a) ? a : `http://${a}`;
  }

  private async call(path: string, method = "GET") {
    const res = await this.fetchImpl(this.base() + path, { method, headers: { "X-Pairing-Code": this.code.trim() } });
    if (!res.ok) throw new Error(`laptop answered ${path} with an error`);
    return res.json();
  }

  async poll(onCopy: (copy: Copy) => void): Promise<void> {
    try {
      const body = await this.call("/copies");
      for (const c of body.copies as Copy[]) {
        if (this.seen.has(c.id)) continue;
        this.seen.add(c.id);
        if (c.device === "laptop") onCopy(c);
      }
    } catch {
      // The laptop is not reachable right now; the next poll tries again.
    }
  }

  start(onCopy: (copy: Copy) => void): void {
    this.stop();
    void this.poll(onCopy);
    this.timer = setInterval(() => void this.poll(onCopy), this.intervalMs);
  }

  stop(): void {
    if (this.timer !== undefined) clearInterval(this.timer);
    this.timer = undefined;
  }

  async setPinned(id: string, pinned: boolean): Promise<void> {
    await this.call(`/pins/${encodeURIComponent(id)}`, pinned ? "POST" : "DELETE");
  }
}

export const STAND_IN_COPIES = [
  "Flight confirmation K7QM2P",
  "https://relate.devpost.com/updates",
  "Table for four, Thursday, 7:30 PM",
  "412 Cedar Court, Mountain View, CA 94040",
];

export class StandInLaptopLink implements LaptopLink {
  readonly kind = "stand-in";
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private onCopy: ((copy: Copy) => void) | undefined;
  private next = 0;

  constructor(
    private now: () => Date = () => new Date(),
    private copyDelayMs = 900, // after the button
    private firstArrivalMs = 4000, // one arrives on its own after opening
  ) {}

  start(onCopy: (copy: Copy) => void): void {
    this.onCopy = onCopy;
    this.later(this.firstArrivalMs);
  }

  stop(): void {
    this.timers.forEach(clearTimeout);
    this.timers.clear();
    this.onCopy = undefined;
  }

  copyOnLaptop(): void {
    this.later(this.copyDelayMs);
  }

  async setPinned(): Promise<void> {}

  private later(delay: number): void {
    const t = setTimeout(() => {
      this.timers.delete(t);
      this.arrive();
    }, delay);
    this.timers.add(t);
  }

  private arrive(): void {
    if (!this.onCopy) return;
    const text = STAND_IN_COPIES[this.next % STAND_IN_COPIES.length];
    this.next += 1;
    const now = this.now();
    this.onCopy({
      id: `laptop-${now.getTime().toString(36)}-${this.next}`,
      text,
      copied_at: now.toISOString().replace(/\.\d+Z$/, "Z"),
      device: "laptop",
      pinned: false,
    });
  }
}

export function createLaptopLink(platform: string, settings?: { address: string; code: string }): LaptopLink | null {
  if (platform === "web") return new StandInLaptopLink();
  if (settings && settings.address.trim() && settings.code.trim()) {
    return new RealLaptopLink(settings.address, settings.code);
  }
  return null;
}
