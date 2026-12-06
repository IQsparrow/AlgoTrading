/** The Ragent mark: an R inside a ring on a dark tile, in palette tokens only. Decorative; the name sits beside it. */
export function Logo() {
  return (
    <svg className="logo-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="9" style={{ fill: "var(--well)" }} />
      <rect x="0.5" y="0.5" width="31" height="31" rx="8.5" fill="none" style={{ stroke: "var(--line-strong)" }} />
      <circle cx="16" cy="16" r="10.2" fill="none" strokeWidth="1.4" style={{ stroke: "var(--muted)" }} />
      <path d="M13 21.5 V10.6 H17 A2.9 2.9 0 0 1 17 16.4 H13 M16.6 16.4 L20 21.5" fill="none" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" style={{ stroke: "var(--text)" }} />
    </svg>
  );
}