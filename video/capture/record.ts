/** npm run capture -- [names…]: records every scenario, or only those whose name contains one of the words. */
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

import { Stage } from "./recorder";
import { SCENARIOS } from "./scenarios";

const base = process.env.VIDEO_WEB_URL ?? "http://localhost:3200";
const out = path.resolve(import.meta.dirname, "..", "recordings");
const wanted = process.argv.slice(2);

await mkdir(out, { recursive: true });
const browser = await chromium.launch({ args: ["--lang=ro-RO", "--font-render-hinting=none"] });
let failed = 0;
for (const scenario of SCENARIOS) {
  if (wanted.length > 0 && !wanted.some((word) => scenario.name.includes(word))) continue;
  try {
    const stage = await Stage.open(browser, base, scenario.url, scenario.name, out);
    await scenario.play(stage);
    await stage.finish();
  } catch (error) {
    failed += 1;
    console.error(`${scenario.name}: FAILED`, error instanceof Error ? error.message : error);
  }
}
await browser.close();
process.exit(failed > 0 ? 1 : 0);
