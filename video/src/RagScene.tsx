import { AbsoluteFill, Easing, interpolate, Sequence, useCurrentFrame, useVideoConfig } from "remotion";

import rag from "./data/rag.json";
import { SANS } from "./fonts";
import { Recording } from "./Recording";
import { COLORS, FPS, WINDOW } from "./theme";
import type { Track } from "./track";

/**
 * Semantic search (RAG) has no screen of its own: it works behind "Întreabă datele". The clip shows a real answer
 * where the SQL found nothing and the examples came from the semantic search, then how that search works.
 * src/data/rag.json is an export of analysis/rag.py on the snapshot: one similarity per indexed mention.
 */
export const MAP_FRAMES = Math.round(8.2 * FPS);

const CENTER = { x: WINDOW.w / 2, y: 433 };
const BRANDS: Record<string, { label: string; color: string }> = {
  orange: { label: "Orange", color: "#FF7900" },
  digi: { label: "Digi", color: "#1E88E5" },
  yoxo: { label: "YOXO", color: "#FFB066" },
};
/** Top-left corner of the card of each hit, by its position in rag.json. */
const CARDS = [
  { x: 62, y: 592 },
  { x: 1128, y: 592 },
  { x: 1128, y: 84 },
  { x: 62, y: 84 },
];
const CARD = { w: 442, h: 190 };

const out = Easing.bezier(0.16, 1, 0.3, 1);
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const entering = { easing: out, ...clamp } as const;

const nearest = Math.max(...rag.similarity);
const farthest = Math.min(...rag.similarity);

/** The distance from the centre is the real similarity; the angle only spreads the dots. */
const DOTS = rag.similarity.map((similarity, i) => {
  const away = (nearest - similarity) / (nearest - farthest);
  const radius = 215 + 520 * away;
  return {
    away,
    x: CENTER.x + Math.cos(rag.angle[i]) * radius * 1.28,
    y: CENTER.y + Math.sin(rag.angle[i]) * radius * 0.82,
  };
});

const Panel: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const frame = useCurrentFrame();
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
        fontFamily: SANS,
        opacity: interpolate(frame, [0, 10], [0, 1], clamp),
      }}
    >
      {children}
    </div>
  );
};

/** A line of text at the bottom of the window, naming what is on screen. */
const Note: React.FC<{ from: number; children: React.ReactNode }> = ({ from, children }) => {
  const frame = useCurrentFrame();
  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 34,
        display: "flex",
        justifyContent: "center",
        fontFamily: SANS,
        opacity: interpolate(frame, [from, from + 12], [0, 1], entering),
        translate: interpolate(frame, [from, from + 16], ["0px 16px", "0px 0px"], entering),
      }}
    >
      <div
        style={{
          padding: "14px 30px",
          borderRadius: 999,
          border: `2px solid ${COLORS.accent}`,
          backgroundColor: "#000000E6",
          color: COLORS.text,
          fontSize: 32,
          fontWeight: 500,
          whiteSpace: "nowrap",
        }}
      >
        {children}
      </div>
    </div>
  );
};

const MeaningMap: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const wave = interpolate(frame, [0.9 * fps, 2.6 * fps], [0, 1000], { easing: Easing.out(Easing.quad), ...clamp });
  const found = 2 * fps;
  return (
    <Panel>
      <svg height={WINDOW.h} style={{ position: "absolute" }} width={WINDOW.w}>
        {DOTS.map((dot, i) => {
          const delay = (i % 97) / 97;
          const shown = interpolate(frame, [delay * 22, delay * 22 + 12], [0, 1], clamp);
          return (
            <circle
              cx={dot.x}
              cy={dot.y}
              fill={COLORS.muted}
              key={i}
              opacity={shown * (0.75 - 0.5 * dot.away)}
              r={5 - 2 * dot.away}
            />
          );
        })}
        <ellipse
          cx={CENTER.x}
          cy={CENTER.y}
          fill="none"
          opacity={interpolate(wave, [0, 60, 900], [0, 0.9, 0], clamp)}
          rx={wave * 1.28}
          ry={wave * 0.82}
          stroke={COLORS.accent}
          strokeWidth={4}
        />
        {rag.hits.map((hit, n) => {
          const start = found + n * 0.65 * fps;
          const dot = DOTS[hit.index];
          const card = CARDS[n];
          const to = { x: card.x < CENTER.x ? card.x + CARD.w : card.x, y: card.y + CARD.h / 2 };
          const drawn = interpolate(frame, [start, start + 16], [0, 1], entering);
          return (
            <g key={hit.index}>
              <line
                opacity={drawn > 0 ? 0.9 : 0}
                stroke={COLORS.accent}
                strokeWidth={3}
                x1={dot.x}
                x2={dot.x + (to.x - dot.x) * drawn}
                y1={dot.y}
                y2={dot.y + (to.y - dot.y) * drawn}
              />
              <circle cx={dot.x} cy={dot.y} fill={COLORS.accent} opacity={0.3 * drawn} r={22} />
              <circle cx={dot.x} cy={dot.y} fill={COLORS.accent} opacity={drawn} r={10} />
            </g>
          );
        })}
      </svg>
      <div
        style={{
          position: "absolute",
          left: CENTER.x,
          top: CENTER.y,
          translate: "-50% -50%",
          scale: interpolate(frame, [4, 20], [0.8, 1], entering),
          opacity: interpolate(frame, [4, 14], [0, 1], entering),
          width: 420,
          padding: "18px 26px",
          borderRadius: 26,
          border: `3px solid ${COLORS.accent}`,
          backgroundColor: COLORS.black,
          boxShadow: `0 0 60px ${COLORS.accent}66`,
          color: COLORS.text,
          fontSize: 32,
          fontWeight: 600,
          lineHeight: 1.2,
          textAlign: "center",
        }}
      >
        „{rag.query}”
      </div>
      {rag.hits.map((hit, n) => {
        const start = found + n * 0.65 * fps + 8;
        const brand = BRANDS[hit.brand];
        const card = CARDS[n];
        return (
          <div
            key={hit.index}
            style={{
              position: "absolute",
              left: card.x,
              top: card.y,
              width: CARD.w,
              height: CARD.h,
              boxSizing: "border-box",
              padding: "18px 24px",
              borderRadius: 16,
              border: `1px solid ${COLORS.accent}`,
              backgroundColor: COLORS.surface,
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
              opacity: interpolate(frame, [start, start + 10], [0, 1], entering),
              scale: interpolate(frame, [start, start + 16], [0.85, 1], entering),
            }}
          >
            <div style={{ color: COLORS.text, fontSize: 31, fontWeight: 500, lineHeight: 1.25 }}>{hit.text}</div>
            <div style={{ display: "flex", alignItems: "center", gap: 12, color: COLORS.muted, fontSize: 22 }}>
              <span style={{ width: 12, height: 12, borderRadius: 6, backgroundColor: brand.color }} />
              <span style={{ color: COLORS.text }}>{brand.label}</span>
              <span>
                {hit.source} · {hit.date}
              </span>
            </div>
          </div>
        );
      })}
      <Note from={1.1 * fps}>
        {rag.similarity.length.toLocaleString("de-DE")} de mențiuni: <span style={{ color: COLORS.accent }}>cu cât mai aproape de centru, cu atât mai aproape ca sens</span>
      </Note>
    </Panel>
  );
};

/** The two parts of the clip; in the showreel, only the map. */
export const RagBody: React.FC<{ track: Track; onlyMap: boolean }> = ({ track, onlyMap }) => {
  const recorded = onlyMap ? 0 : Math.floor(track.duration * FPS);
  return (
    <>
      {onlyMap ? null : (
        <Sequence durationInFrames={recorded} name="Întreabă datele">
          <Recording clip="10-rag" startAt={0} track={track} />
          <div style={{ position: "absolute", left: WINDOW.x, top: WINDOW.y, width: WINDOW.w, height: WINDOW.h }}>
            <Note from={Math.round(((track.marks.answer ?? 0) + 0.6) * FPS)}>
              SQL: 0 rezultate. <span style={{ color: COLORS.accent }}>Căutarea după sens: 3 dovezi.</span>
            </Note>
          </div>
        </Sequence>
      )}
      <Sequence durationInFrames={MAP_FRAMES} from={recorded} name="Căutare după sens">
        <AbsoluteFill>
          <MeaningMap />
        </AbsoluteFill>
      </Sequence>
    </>
  );
};
