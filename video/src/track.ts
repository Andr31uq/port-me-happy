/** What the recorder notes next to each clip. Times in seconds from the start, positions in page pixels (1920 × 1080). */

export type Box = { x: number; y: number; w: number; h: number };

export type Track = {
  duration: number;
  /** [time, x, y] */
  cursor: [number, number, number][];
  clicks: number[];
  /** Where the camera goes from that moment on; null = the whole window. */
  shots: { t: number; box: Box | null }[];
  highlights: { from: number; to: number; box: Box }[];
  marks: Record<string, number>;
};

export const PAGE_WIDTH = 1920;
export const PAGE_HEIGHT = 1080;
