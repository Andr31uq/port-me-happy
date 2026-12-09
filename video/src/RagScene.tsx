import { AbsoluteFill, Easing, interpolate, Sequence, useCurrentFrame, useVideoConfig } from "remotion";

import rag from "./data/rag.json";
import { SANS } from "./fonts";
import { Recording } from "./Recording";
import { COLORS, FPS, WINDOW } from "./theme";
import type { Track } from "./track";

/**
 * Semantic search (RAG) has no screen of its own: it works behind "Întreabă datele". The clip shows a real word
 * search with no result, then the real result of the meaning search for the same words, then how it is used.
 * src/data/rag.json is an export of analysis/rag.py on the snapshot: one similarity per indexed mention.
 */
export const MAP_FRAMES = Math.round(8.2 * FPS);
export const FLOW_FRAMES = Math.round(5.2 * FPS);

const CENTER = { x: WINDOW.w / 2, y: 433 };
const BRANDS: Record<string, { label: string; color: string }> = {
  orange: { label: "Orange", color: "#FF7900" },
  digi: { label: "Digi", color: "#1E88E5" },
  vodafone: { label: "Vodafone", color: "#E60000" },
};
/** Top-left corner of the card of each hit, by its position in rag.json. */
const CARDS = [
  { x: 62, y: 592 },
  { x: 62, y: 84 },
  { x: 1128, y: 592 },
  { x: 1128, y: 84 },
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
        const brand = hit.brand ? BRANDS[hit.brand] : null;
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
              {brand ? (
                <>
                  <span style={{ width: 12, height: 12, borderRadius: 6, backgroundColor: brand.color }} />
                  <span style={{ color: COLORS.text }}>{brand.label}</span>
                </>
              ) : null}
              <span>
                {hit.source} · {hit.date}
              </span>
            </div>
          </div>
        );
      })}
      <Note from={1.1 * fps}>
        1.184 de mențiuni: <span style={{ color: COLORS.accent }}>cu cât mai aproape de centru, cu atât mai aproape ca sens</span>
      </Note>
    </Panel>
  );
};

type Box = { x: number; y: number; w: number; h: number };
const QUESTION: Box = { x: 70, y: 324, w: 400, h: 210 };
const FIGURES: Box = { x: 600, y: 96, w: 480, h: 280 };
const QUOTES: Box = { x: 600, y: 482, w: 480, h: 280 };
const ANSWER: Box = { x: 1210, y: 304, w: 352, h: 250 };

const Step: React.FC<{ box: Box; from: number; title: string; text: string; accent?: boolean; label?: string }> = ({
  box,
  from,
  title,
  text,
  accent,
  label,
}) => {
  const frame = useCurrentFrame();
  return (
    <div
      style={{
        position: "absolute",
        left: box.x,
        top: box.y,
        width: box.w,
        height: box.h,
        boxSizing: "border-box",
        padding: "0 34px",
        borderRadius: 20,
        border: `2px solid ${accent ? COLORS.accent : COLORS.border}`,
        backgroundColor: COLORS.surface,
        boxShadow: accent ? `0 0 46px ${COLORS.accent}44` : undefined,
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        gap: 10,
        opacity: interpolate(frame, [from, from + 10], [0, 1], entering),
        scale: interpolate(frame, [from, from + 18], [0.88, 1], entering),
      }}
    >
      {label ? <div style={{ color: COLORS.accent, fontSize: 26, fontWeight: 600 }}>{label}</div> : null}
      <div style={{ color: COLORS.text, fontSize: 42, fontWeight: 650, lineHeight: 1.1 }}>{title}</div>
      <div style={{ color: COLORS.muted, fontSize: 27, lineHeight: 1.3 }}>{text}</div>
    </div>
  );
};

const Flow: React.FC = () => {
  const frame = useCurrentFrame();
  const path = (a: Box, b: Box) => {
    const x1 = a.x + a.w;
    const y1 = a.y + a.h / 2;
    const x2 = b.x;
    const y2 = b.y + b.h / 2;
    const mid = (x1 + x2) / 2;
    return `M${x1} ${y1} C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`;
  };
  const links = [
    { d: path(QUESTION, FIGURES), from: 14 },
    { d: path(QUESTION, QUOTES), from: 22 },
    { d: path(FIGURES, ANSWER), from: 48 },
    { d: path(QUOTES, ANSWER), from: 48 },
  ];
  return (
    <Panel>
      <svg height={WINDOW.h} style={{ position: "absolute" }} width={WINDOW.w}>
        {links.map(({ d, from }) => (
          <path
            d={d}
            fill="none"
            key={d}
            pathLength={1}
            stroke={COLORS.accent}
            strokeDasharray="1 1"
            strokeDashoffset={interpolate(frame, [from, from + 18], [1, 0], entering)}
            strokeLinecap="round"
            strokeWidth={frame < from ? 0 : 5}
          />
        ))}
      </svg>
      <Step box={QUESTION} from={4} text="în română, în „Întreabă datele”" title="Întrebarea ta" />
      <Step box={FIGURES} from={24} label="Interogare SQL" text="numărate exact, în baza de date" title="Cifrele" />
      <Step
        accent
        box={QUOTES}
        from={32}
        label="Căutare semantică (RAG)"
        text="găsite după sens, cu un model care rulează local"
        title="Citatele"
      />
      <Step box={ANSWER} from={60} text="cifre plus dovezi: vocea clienților" title="Răspunsul" />
      <Note from={76}>
        Cifrele vin mereu din SQL. <span style={{ color: COLORS.accent }}>RAG-ul aduce dovezile.</span>
      </Note>
    </Panel>
  );
};

/** The three parts of the clip; in the showreel, only the map. */
export const RagBody: React.FC<{ track: Track; onlyMap: boolean }> = ({ track, onlyMap }) => {
  const recorded = onlyMap ? 0 : Math.floor(track.duration * FPS);
  return (
    <>
      {onlyMap ? null : (
        <Sequence durationInFrames={recorded} name="Căutare după cuvinte">
          <Recording clip="10-rag" startAt={0} track={track} />
          <div style={{ position: "absolute", left: WINDOW.x, top: WINDOW.y, width: WINDOW.w, height: WINDOW.h }}>
            <Note from={Math.round((track.marks.empty ?? 0) * FPS)}>
              Căutare după cuvinte: <span style={{ color: COLORS.accent }}>0 rezultate</span>
            </Note>
          </div>
        </Sequence>
      )}
      <Sequence durationInFrames={MAP_FRAMES} from={recorded} name="Căutare după sens">
        <AbsoluteFill>
          <MeaningMap />
        </AbsoluteFill>
      </Sequence>
      {onlyMap ? null : (
        <Sequence durationInFrames={FLOW_FRAMES} from={recorded + MAP_FRAMES} name="Cum e folosită">
          <AbsoluteFill>
            <Flow />
          </AbsoluteFill>
        </Sequence>
      )}
    </>
  );
};
