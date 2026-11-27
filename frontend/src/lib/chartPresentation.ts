import type { CandleRow } from "../api/types";
import { toBars, toUtcSeconds, type Bar } from "./candles";

export function displayBars(rows: CandleRow[]): Bar[] {
  const closes = new Map(rows.map((row) => [toUtcSeconds(row[0]), row[4]]));
  return toBars(rows).map((bar) => ({ ...bar, closeText: closes.get(bar.time) }));
}
