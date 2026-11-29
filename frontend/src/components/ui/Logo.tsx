/** The Ragent mark: an R glowing at the bottom of a deep hole in a dark tile. Decorative; the name sits beside it. */
export function Logo() {
  return (
    <svg className="logo-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id="ragent-tile" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1b1e26" />
          <stop offset="1" stopColor="#090a0d" />
        </linearGradient>
        <linearGradient id="ragent-rim" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#7c5cff" />
          <stop offset="1" stopColor="#22d3ee" />
        </linearGradient>
        <radialGradient id="ragent-hole" cx="0.5" cy="0.66" r="0.62">
          <stop offset="0" stopColor="#000" />
          <stop offset="0.6" stopColor="#020204" />
          <stop offset="1" stopColor="#171a21" />
        </radialGradient>
        <radialGradient id="ragent-glow" cx="0.5" cy="0.5" r="0.5">
          <stop offset="0.7" stopColor="#7c5cff" stopOpacity="0" />
          <stop offset="1" stopColor="#22d3ee" stopOpacity="0.35" />
        </radialGradient>
        <linearGradient id="ragent-shade" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#000" stopOpacity="0.95" />
          <stop offset="0.5" stopColor="#000" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#ragent-tile)" />
      <rect x="0.5" y="0.5" width="31" height="31" rx="8.5" fill="none" stroke="#fff" strokeOpacity="0.08" />
      <circle cx="16" cy="16" r="11.6" fill="url(#ragent-glow)" />
      <circle cx="16" cy="16" r="10.2" fill="url(#ragent-hole)" />
      <circle cx="16" cy="16" r="9.3" fill="none" stroke="url(#ragent-shade)" strokeWidth="1.8" />
      <circle cx="16" cy="16" r="10.2" fill="none" stroke="url(#ragent-rim)" strokeWidth="1.4" />
      <path d="M13 21.5 V10.6 H17 A2.9 2.9 0 0 1 17 16.4 H13 M16.6 16.4 L20 21.5" fill="none" stroke="url(#ragent-rim)" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
