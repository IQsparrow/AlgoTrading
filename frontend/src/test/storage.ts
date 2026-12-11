/**
 * Test-only: a working Web Storage for the jsdom tests on every Node version.
 *
 * Node 25 and later define their own global `localStorage` (experimental Web Storage). Without
 * `--localstorage-file` it throws on access or has no methods, and because the global already has
 * the name, vitest's jsdom environment does not replace it with jsdom's. This module puts a working
 * Storage back: jsdom's own when it is reachable, otherwise a plain in-memory one.
 */

export type StorageName = "localStorage" | "sessionStorage";

/** Storage held in a Map; enough of the Web Storage interface for the tests. */
export class MemoryStorage implements Storage {
  private readonly data = new Map<string, string>();

  get length(): number {
    return this.data.size;
  }

  clear(): void {
    this.data.clear();
  }

  getItem(key: string): string | null {
    return this.data.has(String(key)) ? (this.data.get(String(key)) as string) : null;
  }

  key(index: number): string | null {
    return Array.from(this.data.keys())[index] ?? null;
  }

  removeItem(key: string): void {
    this.data.delete(String(key));
  }

  setItem(key: string, value: string): void {
    this.data.set(String(key), String(value));
  }
}

/** True when the value is a Storage that can write, read and remove. Never throws. */
export function storageWorks(value: unknown): value is Storage {
  try {
    const storage = value as Storage;
    const probe = "__storage_probe__";
    storage.setItem(probe, "1");
    const ok = storage.getItem(probe) === "1";
    storage.removeItem(probe);
    return ok;
  } catch {
    return false;
  }
}

/** Reads a property that may be a throwing getter (Node's Web Storage without a file). */
function read(target: object, name: StorageName): unknown {
  try {
    return (target as Record<string, unknown>)[name];
  } catch {
    return undefined;
  }
}

/**
 * Makes `target[name]` a working Storage when it is not one. Prefers `candidate` (jsdom's own),
 * else an in-memory Storage. Returns what was installed, or null when the existing one works.
 */
export function ensureStorage(target: object, name: StorageName, candidate?: unknown): Storage | null {
  if (storageWorks(read(target, name))) return null;
  const replacement = storageWorks(candidate) ? candidate : new MemoryStorage();
  Object.defineProperty(target, name, { configurable: true, enumerable: true, writable: true, value: replacement });
  return replacement;
}
