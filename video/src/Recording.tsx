import { AbsoluteFill, interpolate, OffthreadVideo, staticFile, useCurrentFrame, useVideoConfig } from "remotion";

import { cameraAt, cursorAt } from "./camera";
import { COLORS, WINDOW } from "./theme";
import { PAGE_HEIGHT, PAGE_WIDTH, type Track } from "./track";

const CLICK_SECONDS = 0.5;
const FADE_SECONDS = 0.25;

/** One recording inside its window: zoom, outlines and the pointer come from the track written at capture. */
export const Recording: React.FC<{ clip: string; track: Track; startAt: number }> = ({ clip, track, startAt }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = startAt + frame / fps;

  const view = cameraAt(track.shots, t);
  const scale = WINDOW.w / view.w;
  const toScreen = (x: number, y: number) => ({ x: (x - view.x) * scale, y: (y - view.y) * scale });

  const pointer = cursorAt(track.cursor, t);
  const at = toScreen(pointer.x, pointer.y);
  const click = track.clicks.find((time) => t >= time && t < time + CLICK_SECONDS);
  const pressed = click === undefined ? 1 : (t - click) / CLICK_SECONDS;

  return (
    <div
      style={{
        position: "absolute",
        left: WINDOW.x,
        top: WINDOW.y,
        width: WINDOW.w,
        height: WINDOW.h,
        overflow: "hidden",
        borderRadius: 16,
        border: `1px solid ${COLORS.border}`,
        backgroundColor: COLORS.black,
      }}
    >
      <OffthreadVideo
        muted
        src={staticFile(`${clip}.mp4`)}
        style={{
          position: "absolute",
          left: -view.x * scale,
          top: -view.y * scale,
          width: PAGE_WIDTH * scale,
          height: PAGE_HEIGHT * scale,
        }}
        trimBefore={Math.round(startAt * fps)}
      />
      <AbsoluteFill>
        {track.highlights.map((h) => {
          if (t < h.from || t > h.to) return null;
          const corner = toScreen(h.box.x, h.box.y);
          return (
            <div
              key={h.from}
              style={{
                position: "absolute",
                left: corner.x,
                top: corner.y,
                width: h.box.w * scale,
                height: h.box.h * scale,
                borderRadius: 14,
                border: `3px solid ${COLORS.accent}`,
                boxShadow: `0 0 28px ${COLORS.accent}55`,
                opacity: interpolate(
                  t,
                  [h.from, h.from + FADE_SECONDS, h.to - FADE_SECONDS, h.to],
                  [0, 1, 1, 0],
                  { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
                ),
              }}
            />
          );
        })}
        {click !== undefined ? (
          <div
            style={{
              position: "absolute",
              left: at.x - 34,
              top: at.y - 34,
              width: 68,
              height: 68,
              borderRadius: "50%",
              border: `4px solid ${COLORS.accent}`,
              opacity: 1 - pressed,
              scale: String(0.35 + 0.85 * pressed),
            }}
          />
        ) : null}
        <svg
          height={40}
          style={{ position: "absolute", left: at.x - 4, top: at.y - 3, filter: "drop-shadow(0 2px 4px #000000aa)" }}
          viewBox="0 0 24 30"
          width={32}
        >
          <path
            d="M3 2 L3 23 L8.4 18.2 L12 26.4 L15.6 24.8 L12.1 16.8 L19.4 16.4 Z"
            fill={COLORS.text}
            stroke={COLORS.black}
            strokeLinejoin="round"
            strokeWidth={1.6}
          />
        </svg>
      </AbsoluteFill>
    </div>
  );
};
