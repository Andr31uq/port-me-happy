import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

import { SANS } from "./fonts";
import { Logo } from "./Logo";
import { COLORS } from "./theme";

const entering = { easing: Easing.bezier(0.16, 1, 0.3, 1), extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

const Card: React.FC<{ headline: string; subtitle: string; note: string }> = ({ headline, subtitle, note }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill
      style={{
        backgroundColor: COLORS.black,
        alignItems: "center",
        justifyContent: "center",
        fontFamily: SANS,
        textAlign: "center",
      }}
    >
      <div
        style={{
          opacity: interpolate(frame, [0, 0.4 * fps], [0, 1], entering),
          scale: interpolate(frame, [0, 0.8 * fps], [0.7, 1], entering),
        }}
      >
        <Logo size={132} />
      </div>
      <div
        style={{
          marginTop: 36,
          color: COLORS.text,
          fontSize: 124,
          fontWeight: 700,
          letterSpacing: "-0.03em",
          lineHeight: 1.1,
          opacity: interpolate(frame, [0.2 * fps, 0.8 * fps], [0, 1], entering),
          translate: interpolate(frame, [0.2 * fps, 0.9 * fps], ["0px 30px", "0px 0px"], entering),
        }}
      >
        {headline}
      </div>
      <div
        style={{
          marginTop: 18,
          color: COLORS.text,
          fontSize: 50,
          opacity: interpolate(frame, [0.6 * fps, 1.2 * fps], [0, 1], entering),
          translate: interpolate(frame, [0.6 * fps, 1.3 * fps], ["0px 20px", "0px 0px"], entering),
        }}
      >
        {subtitle}
      </div>
      <div
        style={{
          width: interpolate(frame, [1 * fps, 1.8 * fps], [0, 240], entering),
          height: 4,
          borderRadius: 2,
          marginTop: 44,
          backgroundColor: COLORS.accent,
        }}
      />
      <div
        style={{
          marginTop: 36,
          color: COLORS.muted,
          fontSize: 34,
          opacity: interpolate(frame, [1.3 * fps, 2 * fps], [0, 1], entering),
        }}
      >
        {note}
      </div>
    </AbsoluteFill>
  );
};

// The figures are those of the snapshot the recordings were made on (data/snapshots, 9 December 2026).
export const Opening: React.FC = () => (
  <Card
    headline="Port Me Happy!"
    note="16.698 de mențiuni colectate, 2.073 relevante, analizate de Claude"
    subtitle="Vocea clientului pentru Orange, Digi, Vodafone"
  />
);

export const Closing: React.FC = () => (
  <Card
    headline="Port Me Happy!"
    note="Google Maps, Facebook, YouTube, Reddit, Instagram, Trustpilot, Brand24 · 9 decembrie 2026"
    subtitle="Date reale, în română, despre operatorii din România"
  />
);
