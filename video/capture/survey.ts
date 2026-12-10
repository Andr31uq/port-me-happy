// Opens every screen once, reports errors and saves a screenshot: npm run survey -- [out folder]
import { chromium } from "playwright";

const out = process.argv[2] ?? "recordings/survey";
const base = process.env.VIDEO_WEB_URL ?? "http://localhost:3200";
const routes = {
  overview: "/", matrice: "/competitie", retentie: "/retentie", migrare: "/migrare", geografie: "/geografie",
  alerte: "/alerte?interval=tot", explorer: "/explorer", intreaba: "/intreaba", calitate: "/calitate",
};
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, colorScheme: "dark" });
page.on("console", (m) => m.type() === "error" && console.log("  console:", m.text().slice(0, 300)));
page.on("pageerror", (e) => console.log("  pageerror:", String(e).slice(0, 300)));
page.on("requestfailed", (r) => console.log("  failed:", r.url(), r.failure()?.errorText));
page.on("request", (r) => {
  if (!/^https?:\/\/localhost:(3200|8200)/.test(r.url()) && !r.url().startsWith("data:")) console.log("  external:", r.url());
});
for (const [name, path] of Object.entries(routes)) {
  const response = await page.goto(base + path, { waitUntil: "networkidle" });
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  console.log(name, response?.status(), "height", height);
  await page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
}
await browser.close();
