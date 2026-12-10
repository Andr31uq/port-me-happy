/** The dashboard's own palette (CLAUDE.md, Design). Brand colours appear only inside the recorded charts. */
export const COLORS = {
  black: "#000000",
  background: "#0A0A0A",
  surface: "#141414",
  border: "#262626",
  accent: "#FF7900",
  text: "#FFFFFF",
  muted: "#A3A3A3",
} as const;

export const FPS = 30;
export const WIDTH = 1920;
export const HEIGHT = 1080;

/** Where the recording sits on the canvas. */
export const WINDOW = { x: 144, y: 138, w: 1632, h: 918 } as const;
