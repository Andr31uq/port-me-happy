import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

import type { Feature } from "./features";
import { SANS } from "./fonts";
import { Logo } from "./Logo";
import { RagBody } from "./RagScene";
import { Recording } from "./Recording";
import { COLORS, WINDOW } from "./theme";
import type { Track } from "./track";

const entering = { easing: Easing.bezier(0.16, 1, 0.3, 1), extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

const Header: React.FC<{ feature: Feature }> = ({ feature }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div
      style={{
        position: "absolute",
        left: WINDOW.x,
        top: 26,
        width: WINDOW.w,
        display: "flex",
        justifyContent: "space-between",
        alignItems: "flex-start",
        fontFamily: SANS,
      }}
    >
      <div>
        <div
          style={{
            color: COLORS.text,
            fontSize: 46,
            fontWeight: 600,
            lineHeight: 1.15,
            letterSpacing: "-0.015em",
            opacity: interpolate(frame, [0, 0.5 * fps], [0, 1], entering),
            translate: interpolate(frame, [0, 0.5 * fps], ["-24px 0px", "0px 0px"], entering),
          }}
        >
          {feature.title}
        </div>
        <div
          style={{
            color: COLORS.muted,
            fontSize: 30,
            lineHeight: 1.25,
            marginTop: 4,
            opacity: interpolate(frame, [0.2 * fps, 0.8 * fps], [0, 1], entering),
          }}
        >
          {feature.caption}
        </div>
      </div>
      <div
        style={{ display: "flex", alignItems: "center", gap: 14, color: COLORS.text, fontSize: 28, fontWeight: 600, marginTop: 8 }}
      >
        <Logo size={36} />
        Port Me Happy!
      </div>
    </div>
  );
};

export type FeatureProps = { feature: Feature; track: Track | null; startAt: number; fadeOut: boolean };

/** Title and caption above the recorded screen. */
export const FeatureScene: React.FC<FeatureProps> = ({ feature, track, startAt, fadeOut }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const opacity = fadeOut
    ? interpolate(frame, [0, 0.4 * fps, durationInFrames - 0.5 * fps, durationInFrames - 1], [0, 1, 1, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 1;
  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.background }}>
      <AbsoluteFill style={{ opacity }}>
        <Header feature={feature} />
        {track ? (
          feature.id === "Rag" ? (
            <RagBody onlyMap={!fadeOut} track={track} />
          ) : (
            <Recording clip={feature.clip} startAt={startAt} track={track} />
          )
        ) : null}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
