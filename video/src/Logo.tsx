import { COLORS } from "./theme";

/** The mark in the dashboard's sidebar: a smile inside a rounded square. */
export const Logo: React.FC<{ size: number }> = ({ size }) => (
  <svg fill="none" height={size} viewBox="0 0 24 24" width={size}>
    <rect fill={COLORS.accent} height="24" rx="6" width="24" />
    <circle cx="8.5" cy="9.5" fill={COLORS.black} r="1.5" />
    <circle cx="15.5" cy="9.5" fill={COLORS.black} r="1.5" />
    <path
      d="M7 14c1 2.2 2.8 3.2 5 3.2s4-1 5-3.2"
      stroke={COLORS.black}
      strokeLinecap="round"
      strokeWidth="1.8"
    />
  </svg>
);
