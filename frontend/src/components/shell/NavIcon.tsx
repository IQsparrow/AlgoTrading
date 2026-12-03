import type { ViewId } from "../../lib/nav";

const circle = (cx: number, cy: number, r: number) =>
  `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`;

const PATHS: Record<ViewId | "menu" | "fold" | "unfold", string[]> = {
  chart: ["M3 3v18h18", "M7 15l4-5 3 3 5-7"],
  chain: ["M3 5h18M3 10h18M3 15h18M3 20h18", "M9 5v15M15 5v15"],
  strategies: ["M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1", circle(15, 6, 2), circle(9, 12, 2), circle(17, 18, 2)],
  backtests: [circle(12, 12, 9), "M12 7v5l3 2"],
  deployments: ["M7 4l13 8-13 8z"],
  signals: ["M8.5 8.5a5 5 0 0 0 0 7M15.5 8.5a5 5 0 0 1 0 7M5.5 5.5a9 9 0 0 0 0 13M18.5 5.5a9 9 0 0 1 0 13", circle(12, 12, 1)],
  journal: ["M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z", "M8 9h7M8 13h7"],
  summary: ["M4 6h16v14H4z", "M4 10h16M9 3v4M15 3v4"],
  "fx-chart": [circle(12, 12, 9), "M3 12h18", "M12 3a14 14 0 0 1 0 18a14 14 0 0 1 0-18"],
  "fx-tools": ["M6 3h12v18H6z", "M9 7h6", "M9 12h1M14 12h1M9 16h1M14 16h1"],
  "fx-backtest": [circle(12, 12, 9), "M12 7v5l3 2", "M3 21h4"],
  "mt5-markets": ["M3 20h18", "M6 20V10", "M12 20V4", "M18 20v-7"],
  "mt5-bots": ["M5 8h14v10H5z", "M12 4v4", "M9 13h.01M15 13h.01", "M9 16h6"],
  mt5: ["M4 5h16v11H4z", "M8 20h8M12 16v4", "M7 12l3-3 2 2 4-4"],
  connections: ["M9 3v5M15 3v5", "M6 8h12v3a6 6 0 0 1-12 0z", "M12 17v4"],
  rates: ["M19 5L5 19", circle(7, 7, 2), circle(17, 17, 2)],
  ai: ["M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z"],
  alerts: ["M6 16V11a6 6 0 0 1 12 0v5l2 2H4z", "M10 21h4"],
  users: [circle(9, 8, 3), "M3 20a6 6 0 0 1 12 0", circle(17, 9, 2.5), "M16 14a5 5 0 0 1 5 5"],
  account: [circle(12, 8, 4), "M4 21a8 8 0 0 1 16 0"],
  menu: ["M4 6h16M4 12h16M4 18h16"],
  fold: ["M15 6l-6 6 6 6"],
  unfold: ["M9 6l6 6-6 6"],
};

export type IconName = keyof typeof PATHS;

export function NavIcon({ name }: { name: IconName }) {
  return (
    <svg
      className="nav-icon"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
