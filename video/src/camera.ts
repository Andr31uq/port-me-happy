import { Easing } from "remotion";

import { PAGE_HEIGHT, PAGE_WIDTH, type Box, type Track } from "./track";

/** The part of the page on screen; its shape is always 16:9. */
export type View = { x: number; y: number; w: number };

const FULL: View = { x: 0, y: 0, w: PAGE_WIDTH };
const MAX_ZOOM = 1.75;
const MOVE_SECONDS = 1;
const RATIO = PAGE_HEIGHT / PAGE_WIDTH;

const ease = Easing.bezier(0.4, 0, 0.1, 1);
const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));
const mix = (a: number, b: number, p: number) => a + (b - a) * p;

function viewFor(box: Box | null): View {
  if (box === null) return FULL;
  const w = clamp(Math.max(box.w, box.h / RATIO), PAGE_WIDTH / MAX_ZOOM, PAGE_WIDTH);
  return {
    w,
    x: clamp(box.x + box.w / 2 - w / 2, 0, PAGE_WIDTH - w),
    y: clamp(box.y + box.h / 2 - (w * RATIO) / 2, 0, PAGE_HEIGHT - w * RATIO),
  };
}

/** Where the camera is at second `t`; every move starts from wherever the previous one had got to. */
export function cameraAt(shots: Track["shots"], t: number): View {
  let view = FULL;
  shots.forEach((shot, i) => {
    if (t < shot.t) return;
    const until = Math.min(t, shots[i + 1]?.t ?? t);
    const p = ease(clamp((until - shot.t) / MOVE_SECONDS, 0, 1));
    const target = viewFor(shot.box);
    view = { x: mix(view.x, target.x, p), y: mix(view.y, target.y, p), w: mix(view.w, target.w, p) };
  });
  return view;
}

/** The pointer at second `t`, in page pixels. */
export function cursorAt(cursor: Track["cursor"], t: number): { x: number; y: number } {
  let i = cursor.findIndex(([time]) => time > t);
  if (i === -1) i = cursor.length;
  const before = cursor[Math.max(0, i - 1)];
  const after = cursor[Math.min(cursor.length - 1, i)];
  const gap = after[0] - before[0];
  const p = gap > 0 ? clamp((t - before[0]) / gap, 0, 1) : 0;
  return { x: mix(before[1], after[1], p), y: mix(before[2], after[2], p) };
}
