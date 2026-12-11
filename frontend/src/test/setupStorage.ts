/**
 * Vitest setup file (vite.config.ts `test.setupFiles`). On Node 25+ the global Web Storage of Node
 * shadows jsdom's; this restores a working localStorage and sessionStorage in every jsdom test file.
 * Node-environment test files are left as they are (they pass their own storage fakes).
 */
import { ensureStorage, type StorageName } from "./storage";

const jsdomWindow = (globalThis as { jsdom?: { window?: Record<string, unknown> } }).jsdom?.window;
const names: StorageName[] = ["localStorage", "sessionStorage"];

if (jsdomWindow !== undefined) {
  for (const name of names) {
    let candidate: unknown;
    try {
      candidate = jsdomWindow[name];
    } catch {
      candidate = undefined;
    }
    ensureStorage(globalThis, name, candidate);
  }
}
