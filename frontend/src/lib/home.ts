import type { HomeAutomation, HomeSummary } from "../api/home";

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function automationPart(items: HomeAutomation[], what: { one: string; many?: string }): string {
  if (items.length === 0) return `No ${what.many ?? `${what.one}s`} yet.`;
  const count = (status: string) => items.filter((a) => a.status === status).length;
  const running = count("running");
  const rest = [
    count("paused") > 0 ? `${count("paused")} paused` : "",
    count("starting") > 0 ? `${count("starting")} starting` : "",
    count("error") > 0 ? `${count("error")} stopped by an error` : "",
    count("stopped") > 0 ? `${count("stopped")} stopped` : "",
  ].filter(Boolean);
  const head = running > 0 ? `${plural(running, what.one, what.many)} running` : `No ${what.many ?? `${what.one}s`} running`;
  return `${head}${rest.length > 0 ? `, ${rest.join(", ")}` : ""}.`;
}

/** The Home screen's one sentence: what is running and what is waiting (docs/30 section 3.6). */
export function homeSentence(summary: HomeSummary): string {
  if (summary.market === "india") {
    if (summary.accounts === 0) return "No paper account yet. Create one in Automation to start a deployment.";
    return `${automationPart(summary.automation, { one: "deployment" })} Nothing is waiting for you.`;
  }
  if (summary.connection_id === null) return "No MT5 connection yet. Add one in Settings to see the account and run bots.";
  const bots = automationPart(summary.automation, { one: "bot" });
  const waiting = summary.approvals_waiting > 0
    ? `${plural(summary.approvals_waiting, "order")} ${summary.approvals_waiting === 1 ? "waits" : "wait"} for your approval.`
    : "Nothing is waiting for you.";
  const bridge = summary.connected ? "" : " The bridge has not checked in yet.";
  return `${bots} ${waiting}${bridge}`;
}

export interface CurveShape {
  /** SVG path in a 0..width by 0..height box, top is the highest value. */
  line: string;
  area: string;
  min: string;
  max: string;
  first: string;
  last: string;
}

/** Points scaled into a box for a plain SVG line. Values stay exact strings for the labels. */
export function curveShape(points: { day: string; value: string }[], width: number, height: number): CurveShape | null {
  if (points.length < 2) return null;
  const values = points.map((p) => Number(p.value));
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const x = (i: number) => (i / (points.length - 1)) * width;
  const y = (v: number) => height - ((v - lo) / span) * height;
  const coords = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
  const line = `M${coords.join(" L")}`;
  const byValue = [...points].sort((a, b) => Number(a.value) - Number(b.value));
  return {
    line,
    area: `${line} L${width},${height} L0,${height} Z`,
    min: byValue[0].value,
    max: byValue[byValue.length - 1].value,
    first: points[0].value,
    last: points[points.length - 1].value,
  };
}

/** The change from the first point to the last, as an exact decimal string with two places. */
export function curveChange(first: string, last: string): string {
  const scale = 100n;
  const cents = (v: string) => {
    const [whole, frac = ""] = v.replace("-", "").split(".");
    const n = BigInt(whole) * scale + BigInt((frac + "00").slice(0, 2));
    return v.startsWith("-") ? -n : n;
  };
  const diff = cents(last) - cents(first);
  const abs = diff < 0n ? -diff : diff;
  return `${diff < 0n ? "-" : ""}${abs / scale}.${(abs % scale).toString().padStart(2, "0")}`;
}
