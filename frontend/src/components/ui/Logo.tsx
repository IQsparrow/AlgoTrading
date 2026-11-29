/** The Sparrow mark: a sparrow whose wing is a rising price line. Decorative; the name sits beside it. */
export function Logo() {
  return (
    <svg className="logo-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="#0b0c0f" />
      <path d="M7 22 L2.5 20.5 L4 23.2 L2.8 26.8 L9 25 Z" fill="#f2a65a" />
      <path d="M5.5 23 C7.5 16 13 12.5 19 13.5 C20.5 10 24 8.5 28 9.6 L24.8 12.8 C25.6 19.5 19 25 11.8 25 C8.8 25 6.8 24.3 5.5 23 Z" fill="#f2a65a" />
      <circle cx="22.9" cy="12" r="1.1" fill="#0b0c0f" />
      <path d="M9.5 21.5 L14 16.8 L17.3 19.4 L21.2 15.2" fill="none" stroke="#0b0c0f" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M9.5 21.5 L14 16.8 L17.3 19.4 L21.2 15.2" fill="none" stroke="#34c98e" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
