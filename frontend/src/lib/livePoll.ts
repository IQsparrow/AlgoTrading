/** One poll per distinct instrument and timeframe, however many chart panes show it. */
export function pollKey(instrumentId: string, timeframe: string): string {
  return `${instrumentId}|${timeframe}`;
}

export interface PollListener<T> {
  onData: (data: T) => void;
  onError: (error: unknown) => void;
}

interface Entry<T> {
  instrumentId: string;
  timeframe: string;
  listeners: Set<PollListener<T>>;
  timer: ReturnType<typeof setInterval>;
  inFlight: boolean;
  last: { data: T } | null;
}

export class LivePollHub<T> {
  private readonly entries = new Map<string, Entry<T>>();

  constructor(private readonly fetcher: (instrumentId: string, timeframe: string) => Promise<T>, private readonly intervalMs: number) {}

  /** The first listener for a series starts its poll; later ones share it and get the latest answer at once. */
  subscribe(instrumentId: string, timeframe: string, listener: PollListener<T>): () => void {
    const key = pollKey(instrumentId, timeframe);
    let entry = this.entries.get(key);
    if (!entry) {
      const created: Entry<T> = {
        instrumentId, timeframe, listeners: new Set(), inFlight: false, last: null,
        timer: setInterval(() => void this.poll(key), this.intervalMs),
      };
      this.entries.set(key, created);
      entry = created;
      entry.listeners.add(listener);
      void this.poll(key);
    } else {
      entry.listeners.add(listener);
      if (entry.last) listener.onData(entry.last.data);
    }
    return () => this.unsubscribe(key, listener);
  }

  private unsubscribe(key: string, listener: PollListener<T>): void {
    const entry = this.entries.get(key);
    if (!entry) return;
    entry.listeners.delete(listener);
    if (entry.listeners.size === 0) {
      clearInterval(entry.timer);
      this.entries.delete(key);
    }
  }

  private async poll(key: string): Promise<void> {
    const entry = this.entries.get(key);
    if (!entry || entry.inFlight) return;
    entry.inFlight = true;
    try {
      const data = await this.fetcher(entry.instrumentId, entry.timeframe);
      if (this.entries.get(key) !== entry) return;
      entry.last = { data };
      for (const l of [...entry.listeners]) l.onData(data);
    } catch (error) {
      if (this.entries.get(key) !== entry) return;
      for (const l of [...entry.listeners]) l.onError(error);
    } finally {
      entry.inFlight = false;
    }
  }

  /** The series being polled right now. */
  activeKeys(): string[] {
    return [...this.entries.keys()];
  }

  listenerCount(instrumentId: string, timeframe: string): number {
    return this.entries.get(pollKey(instrumentId, timeframe))?.listeners.size ?? 0;
  }
}
