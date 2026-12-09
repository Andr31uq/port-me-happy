import type React from "react";

/** Port Me Happy! mark: a smile inside a rounded square. */
export const LogoIcon = (props: React.ComponentProps<"svg">) => (
  <svg
    aria-hidden="true"
    fill="none"
    viewBox="0 0 24 24"
    xmlns="http://www.w3.org/2000/svg"
    {...props}
  >
    <rect fill="var(--brand-orange)" height="24" rx="6" width="24" />
    <circle cx="8.5" cy="9.5" fill="#000" r="1.5" />
    <circle cx="15.5" cy="9.5" fill="#000" r="1.5" />
    <path
      d="M7 14c1 2.2 2.8 3.2 5 3.2s4-1 5-3.2"
      stroke="#000"
      strokeLinecap="round"
      strokeWidth="1.8"
    />
  </svg>
);
