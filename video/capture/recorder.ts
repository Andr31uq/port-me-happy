/**
 * Records one scenario of the real app.
 *
 * Playwright's own `recordVideo` is capped at about 1 Mbps, too soft for small text, so frames come from the
 * DevTools screencast (sharp JPEGs with timestamps) and ffmpeg turns them into a constant 30 fps file.
 * Pointer, clicks and camera hints are written next to the clip as JSON; Remotion draws them.
 */
import { spawn } from "node:child_process";
import { mkdir, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import type { Browser, CDPSession, Locator, Page } from "playwright";

import type { Box, Track } from "../src/track";

export const VIEW = { width: 1920, height: 1080 } as const;
const SCALE = 1.5;
const FPS = 30;

export type Target = Locator | Box;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const easeInOut = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);

function run(command: string, args: string[]): Promise<void> {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { stdio: ["ignore", "ignore", "pipe"] });
    let stderr = "";
    child.stderr.on("data", (chunk) => (stderr += chunk));
    child.on("error", reject);
    child.on("close", (code) =>
      code === 0 ? resolve() : reject(new Error(`${command} failed: ${stderr.slice(-800)}`))
    );
  });
}

export class Stage {
  private frames: { ts: number; file: string }[] = [];
  private writes: Promise<void>[] = [];
  private t0 = 0;
  private at = { x: 1500, y: 1010 };
  private readonly track: Track = { duration: 0, cursor: [], clicks: [], shots: [], highlights: [], marks: {} };

  private constructor(
    readonly page: Page,
    private readonly cdp: CDPSession,
    private readonly name: string,
    private readonly out: string
  ) {}

  /** Opens `url`, waits until it is still, then starts recording: no loading flash in the clip. */
  static async open(browser: Browser, base: string, url: string, name: string, out: string): Promise<Stage> {
    const context = await browser.newContext({
      viewport: VIEW,
      deviceScaleFactor: SCALE,
      colorScheme: "dark",
      locale: "ro-RO",
      timezoneId: "Europe/Bucharest",
    });
    // tsx (esbuild) wraps named functions in __name(), which does not exist inside the page.
    await context.addInitScript("globalThis.__name = (fn) => fn");
    const page = await context.newPage();
    page.on("pageerror", (error) => console.warn(`  [${name}] page error: ${error.message}`));
    // A recording must never start a collection, whatever a scenario does.
    await context.route("**/api/collect/**", (route) =>
      route.request().method() === "POST" ? route.abort() : route.continue()
    );
    await page.goto(base + url, { waitUntil: "networkidle" });
    await page.evaluate(() => document.fonts.ready);
    const stage = new Stage(page, await context.newCDPSession(page), name, out);
    await page.mouse.move(stage.at.x, stage.at.y);
    await sleep(400);
    await stage.start();
    return stage;
  }

  private get framesDir() {
    return path.join(this.out, ".frames", this.name);
  }

  private now() {
    return Date.now() / 1000 - this.t0;
  }

  private async start() {
    await rm(this.framesDir, { recursive: true, force: true });
    await mkdir(this.framesDir, { recursive: true });
    this.cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
      const file = path.join(this.framesDir, `${String(this.frames.length).padStart(5, "0")}.jpg`);
      this.frames.push({ ts: metadata.timestamp ?? Date.now() / 1000, file });
      this.writes.push(writeFile(file, Buffer.from(data, "base64")));
      void this.cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => undefined);
    });
    await this.cdp.send("Page.startScreencast", {
      format: "jpeg",
      quality: 94,
      maxWidth: VIEW.width * SCALE,
      maxHeight: VIEW.height * SCALE,
      everyNthFrame: 1,
    });
    await sleep(300);
    this.t0 = Date.now() / 1000;
    this.logCursor();
  }

  private logCursor() {
    this.track.cursor.push([Number(this.now().toFixed(3)), Math.round(this.at.x), Math.round(this.at.y)]);
  }

  async box(target: Target): Promise<Box> {
    if ("x" in target) return target;
    const box = await target.boundingBox();
    if (!box) throw new Error(`[${this.name}] nothing on screen for ${target}`);
    return { x: box.x, y: box.y, w: box.width, h: box.height };
  }

  wait(seconds: number) {
    return sleep(seconds * 1000);
  }

  mark(name: string) {
    this.track.marks[name] = Number(this.now().toFixed(3));
  }

  /** Camera moves to the target (plus some air around it); `null` = the whole window. */
  async shot(target: Target | null, pad = 24) {
    const t = Number(this.now().toFixed(3));
    if (target === null) {
      this.track.shots.push({ t, box: null });
      return;
    }
    const b = await this.box(target);
    this.track.shots.push({ t, box: { x: b.x - pad, y: b.y - pad, w: b.w + 2 * pad, h: b.h + 2 * pad } });
  }

  /** An outline around the target for some seconds; the scenario goes on meanwhile. */
  async highlight(target: Target, seconds: number, pad = 6) {
    const b = await this.box(target);
    const t = this.now();
    this.track.highlights.push({
      from: Number(t.toFixed(3)),
      to: Number((t + seconds).toFixed(3)),
      box: { x: b.x - pad, y: b.y - pad, w: b.w + 2 * pad, h: b.h + 2 * pad },
    });
  }

  /** Moves the real pointer, slowly enough to follow. */
  async move(target: Target, seconds = 0.9, offset: { x?: number; y?: number } = {}) {
    const b = await this.box(target);
    const to = { x: b.x + b.w * (offset.x ?? 0.5), y: b.y + b.h * (offset.y ?? 0.5) };
    const from = { ...this.at };
    const start = Date.now();
    for (;;) {
      const p = Math.min(1, (Date.now() - start) / (seconds * 1000));
      const e = easeInOut(p);
      this.at = { x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e };
      await this.page.mouse.move(this.at.x, this.at.y);
      this.logCursor();
      if (p >= 1) return;
      await sleep(16);
    }
  }

  async click(target: Target, seconds = 0.9, offset: { x?: number; y?: number } = {}) {
    await this.move(target, seconds, offset);
    await sleep(150);
    this.track.clicks.push(Number(this.now().toFixed(3)));
    this.logCursor();
    await this.page.mouse.down();
    await sleep(60);
    await this.page.mouse.up();
  }

  async type(text: string, perChar = 45) {
    await this.page.keyboard.type(text, { delay: perChar });
  }

  /** Scrolls the nearest scrolling panel so that `target` sits `top` px below the top of that panel. */
  async scrollTo(target: Locator, seconds = 1.4, top = 24) {
    await target.evaluate(
      async (element, { ms, gap }) => {
        let panel = element.parentElement;
        while (panel && !(/auto|scroll/.test(getComputedStyle(panel).overflowY) && panel.scrollHeight > panel.clientHeight + 1))
          panel = panel.parentElement;
        if (!panel) return;
        const box = panel;
        const from = box.scrollTop;
        const wanted = from + element.getBoundingClientRect().top - box.getBoundingClientRect().top - gap;
        const to = Math.max(0, Math.min(box.scrollHeight - box.clientHeight, wanted));
        const start = performance.now();
        await new Promise<void>((done) => {
          const step = () => {
            const p = Math.min(1, (performance.now() - start) / ms);
            const e = p < 0.5 ? 4 * p ** 3 : 1 - (-2 * p + 2) ** 3 / 2;
            box.scrollTop = from + (to - from) * e;
            if (p < 1) requestAnimationFrame(step);
            else done();
          };
          requestAnimationFrame(step);
        });
      },
      { ms: seconds * 1000, gap: top }
    );
    await sleep(80);
  }

  /** Stops, writes `<name>.mp4` and `<name>.json`, and reports how smooth the recording was. */
  async finish() {
    this.track.duration = Number(this.now().toFixed(3));
    const end = this.t0 + this.track.duration;
    await this.cdp.send("Page.stopScreencast");
    await Promise.all(this.writes);
    await this.page.context().close();

    // The last frame painted before the start is what the clip opens with.
    let first = this.frames.findIndex((f) => f.ts > this.t0) - 1;
    if (first < 0) first = this.frames.length > 0 && this.frames[0].ts <= this.t0 ? this.frames.length - 1 : 0;
    const used = this.frames.slice(first).filter((f, i) => i === 0 || f.ts < end);
    if (used.length === 0) throw new Error(`[${this.name}] no frames recorded`);
    const lines = ["ffconcat version 1.0"];
    used.forEach((f, i) => {
      const from = i === 0 ? this.t0 : f.ts;
      const to = i + 1 < used.length ? used[i + 1].ts : end;
      lines.push(`file '${path.basename(f.file)}'`, `duration ${Math.max(0.001, to - from).toFixed(4)}`);
    });
    lines.push(`file '${path.basename(used[used.length - 1].file)}'`);
    const list = path.join(this.framesDir, "list.ffconcat");
    await writeFile(list, lines.join("\n"));

    const clip = path.join(this.out, `${this.name}.mp4`);
    await run("ffmpeg", [
      "-y", "-f", "concat", "-safe", "0", "-i", list,
      "-vf", `fps=${FPS},scale=${VIEW.width * SCALE}:${VIEW.height * SCALE}:flags=lanczos:out_color_matrix=bt709:out_range=tv,format=yuv420p`,
      "-t", String(this.track.duration),
      "-c:v", "libx264", "-preset", "medium", "-crf", "15", "-g", "15",
      "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
      "-movflags", "+faststart", clip,
    ]);
    await writeFile(path.join(this.out, `${this.name}.json`), JSON.stringify(this.track));
    await rm(this.framesDir, { recursive: true, force: true });
    console.log(`${this.name}: ${this.track.duration.toFixed(1)} s, ${used.length} frames captured`);
  }
}
