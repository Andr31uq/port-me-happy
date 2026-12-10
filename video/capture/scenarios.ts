/**
 * One slow walk through each screen, on the real snapshot.
 *
 * The examples are chosen so that no text on camera names a person (reviews sometimes name shop employees):
 * before changing a cell, filter or question here, read what it brings on screen.
 */
import type { Box } from "../src/track";
import type { Stage } from "./recorder";

export type Scenario = { name: string; url: string; play: (stage: Stage) => Promise<void> };

/** The page without its sidebar. */
const CONTENT: Box = { x: 262, y: 104, w: 1644, h: 924 };

const overview: Scenario = {
  name: "01-overview",
  url: "/",
  async play(s) {
    const card = (title: string) =>
      s.page.locator('[data-slot="card"]').filter({ hasText: title }).first();
    const kpi = (brand: string) => s.page.getByText(brand, { exact: true }).last();
    await s.wait(1.2);
    s.mark("funnel");
    const funnel = card("Starea datelor");
    await s.shot(funnel, 60);
    await s.highlight(funnel, 2.4);
    await s.move(funnel, 1, { x: 0.8, y: 0.7 });
    await s.wait(1.6);
    s.mark("kpi");
    await s.shot(CONTENT, 0);
    await s.move({ x: 300, y: 450, w: 240, h: 40 }, 0.9);
    await s.wait(0.8);
    await s.move(kpi("YOXO"), 0.8);
    await s.wait(0.8);
    await s.move({ x: 860, y: 450, w: 240, h: 40 }, 0.8);
    await s.wait(0.6);
    await s.move({ x: 1400, y: 450, w: 240, h: 40 }, 0.8);
    await s.wait(0.8);
    s.mark("filters");
    const filters = s.page.getByRole("group", { name: "Filtre globale" });
    const refresh = s.page.getByRole("button", { name: "Refresh live" });
    await s.shot({ x: 262, y: 8, w: 1644, h: 560 }, 0);
    await s.highlight(filters, 1.8);
    await s.move({ x: 860, y: 70, w: 100, h: 20 }, 0.9);
    await s.wait(0.9);
    // Shown, never pressed: a real press would start a collection.
    await s.highlight(refresh, 1.7);
    await s.move(refresh, 0.9, { y: 0.9 });
    await s.wait(1);
    s.mark("trend");
    const trend = card("Trend săptămânal");
    await s.shot(CONTENT, 0);
    await s.scrollTo(trend, 1.4, 30);
    const plot = trend.locator(".recharts-wrapper").first();
    await s.move(plot, 0.7, { x: 0.45, y: 0.5 });
    await s.move(plot, 2.4, { x: 0.93, y: 0.5 });
    await s.wait(1);
  },
};

const matrix: Scenario = {
  name: "02-matrix",
  url: "/competitie",
  async play(s) {
    const cell = (name: RegExp) => s.page.getByRole("button", { name });
    await s.wait(1);
    s.mark("heatmap");
    await s.shot({ x: 285, y: 220, w: 1600, h: 640 }, 0);
    await s.move(cell(/^Orange, Preț/), 0.9);
    await s.wait(0.5);
    await s.move(cell(/^Digi, Preț/), 0.8);
    await s.wait(0.9);
    s.mark("cell");
    const chosen = cell(/^Vodafone, Preț/);
    await s.highlight(chosen, 1.1, 3);
    await s.click(chosen, 0.9);
    const sheet = s.page.getByRole("dialog");
    await sheet.getByRole("listitem").first().waitFor();
    await s.wait(0.5);
    s.mark("quotes");
    await s.shot({ x: 900, y: 0, w: 1020, h: 574 }, 0);
    await s.move(sheet.getByRole("listitem").first(), 0.9, { y: 0.4 });
    await s.wait(1.8);
    const more = sheet.getByRole("button", { name: "Arată tot textul" }).first();
    s.mark("expand");
    await s.highlight(more, 1);
    await s.click(more, 0.9);
    await s.wait(0.6);
    await s.shot({ x: 900, y: 250, w: 1020, h: 574 }, 0);
    await s.wait(2.2);
    await s.shot(null);
    await s.wait(1.3);
  },
};

const retention: Scenario = {
  name: "03-retention",
  url: "/retentie",
  async play(s) {
    const card = (driver: string) =>
      s.page.locator('[data-slot="card"]').filter({ has: s.page.getByText(driver, { exact: true }) }).first();
    const leaving = s.page
      .locator('[data-slot="card"]')
      .filter({ has: s.page.getByRole("heading", { name: /^Cine spune că pleacă/ }) });
    await s.wait(0.9);
    s.mark("leaving");
    await s.shot(CONTENT, 0);
    await s.highlight(leaving, 2.8);
    await s.move(leaving, 1, { x: 0.25, y: 0.5 });
    await s.wait(2);
    s.mark("push");
    await s.highlight(card("PUSH"), 2.4);
    await s.move(card("PUSH"), 0.9, { x: 0.45, y: 0.25 });
    await s.wait(1.6);
    s.mark("stay");
    await s.highlight(card("STAY"), 2.2);
    await s.move(card("STAY"), 0.8, { x: 0.45, y: 0.25 });
    await s.wait(1.5);
    s.mark("pull");
    await s.scrollTo(card("PULL"), 1.3, 20);
    await s.highlight(card("PULL"), 1.9);
    await s.move(card("PULL"), 0.6, { x: 0.45, y: 0.15 });
    await s.wait(1.3);
    s.mark("barrier");
    await s.highlight(card("BARRIER"), 1.9);
    await s.move(card("BARRIER"), 0.7, { x: 0.45, y: 0.15 });
    await s.wait(1.2);
    s.mark("operator");
    const tabs = s.page.getByRole("navigation", { name: "Operator" });
    await s.shot(null);
    await s.scrollTo(tabs, 0.9, 40);
    await s.click(tabs.getByRole("link", { name: "Digi" }), 0.7);
    await s.page.getByText("cu opinii despre Digi").waitFor();
    await s.wait(1.6);
  },
};

const migration: Scenario = {
  name: "04-migration",
  url: "/migrare",
  async play(s) {
    const flow = (name: RegExp) => s.page.getByRole("button", { name });
    await s.wait(1);
    s.mark("sankey");
    const sankey = s.page.getByRole("group", { name: "Fluxuri de migrare" });
    await s.shot(sankey, 30);
    await s.wait(0.8);
    await s.move(flow(/^Orange → Digi/), 1, { x: 0.45 });
    await s.wait(1.6);
    await s.move(flow(/^Vodafone → Digi/), 0.9, { x: 0.4, y: 0.5 });
    await s.wait(1.4);
    await s.move(flow(/^Digi → Orange/), 0.9, { x: 0.4, y: 0.4 });
    await s.wait(1.4);
    s.mark("table");
    const table = s.page.locator('[data-slot="card"]').filter({ hasText: "Toate migrările" });
    await s.shot(CONTENT, 0);
    await s.scrollTo(table, 1.5, 30);
    await s.shot({ x: 270, y: 110, w: 1630, h: 560 }, 0);
    const rows = table.getByRole("row");
    await s.move(rows.nth(1), 0.8, { x: 0.42 });
    await s.wait(1.2);
    await s.move(rows.nth(3), 0.9, { x: 0.42 });
    await s.wait(1.8);
  },
};

const geography: Scenario = {
  name: "05-geography",
  url: "/geografie",
  async play(s) {
    const county = (name: string) =>
      s.page.getByRole("button", { name: new RegExp(`^${name}: `) });
    await s.wait(0.9);
    s.mark("map");
    await s.shot({ x: 440, y: 225, w: 1460, h: 820 }, 0);
    await s.highlight({ x: 1567, y: 462, w: 322, h: 204 }, 4.2, 4);
    await s.move(county("Timiș"), 1);
    await s.wait(0.8);
    await s.move(county("Cluj"), 0.8);
    await s.wait(0.8);
    await s.move(county("Suceava"), 0.8);
    await s.wait(0.8);
    s.mark("compare");
    const compare = s.page.getByRole("button", { name: "Compară", exact: true });
    await s.highlight(compare, 1.3);
    await s.click(compare, 0.9);
    await s.wait(0.25);
    await s.click(county("Timiș"), 0.9);
    await s.wait(0.25);
    await s.click(county("Cluj"), 0.7);
    await s.wait(0.25);
    await s.click(county("București"), 0.8);
    await s.page.getByRole("heading", { name: "Sentiment mediu" }).waitFor();
    await s.wait(0.5);
    s.mark("table");
    const card = s.page.locator('[data-slot="card"]').filter({ hasText: "Comparație între județe" });
    await s.shot(CONTENT, 0);
    await s.scrollTo(card, 1.5, 20);
    await s.move(card, 0.6, { x: 0.8, y: 0.25 });
    await s.wait(1.2);
    s.mark("bars");
    const bars = s.page.locator("figure").filter({ hasText: "Sentiment mediu" });
    await s.scrollTo(bars, 1.3, 20);
    await s.shot(bars, 20);
    await s.wait(2.6);
  },
};

const alerts: Scenario = {
  name: "06-alerts",
  // Only these two operators: some quotes of the others are too vulgar for a presentation.
  url: "/alerte?interval=30z&brands=orange,vodafone",
  async play(s) {
    const card = (title: string) =>
      s.page.locator('[data-slot="card"]').filter({ has: s.page.getByRole("heading", { name: title }) }).first(); // the older alerts follow the recent ones
    const first = card("Orange · Calitatea internetului");
    await s.wait(1.4);
    s.mark("detail");
    await s.shot(first, 30);
    await s.highlight(first.getByText(/^z = /), 2, 4);
    await s.move(first.getByText(/^z = /), 1);
    await s.wait(1.6);
    await s.highlight(first.locator('[data-slot="card-content"] > p').first(), 2.2, 6);
    await s.move(first, 0.8, { x: 0.5, y: 0.3 });
    await s.wait(1.8);
    s.mark("quotes");
    await s.highlight(first.getByRole("list"), 2.4, 6);
    await s.move(first.getByRole("listitem").nth(1), 0.8, { x: 0.45 });
    await s.wait(2);
    s.mark("list");
    await s.shot(CONTENT, 0);
    await s.scrollTo(card("Vodafone · Facturare"), 1.6, 24);
    await s.wait(2.6);
  },
};

const explorer: Scenario = {
  name: "07-explorer",
  url: "/explorer?brands=orange&sources=reddit,youtube&category=network_quality",
  async play(s) {
    await s.wait(1.2);
    s.mark("filters");
    const controls = s.page.getByRole("search");
    await s.shot({ x: 270, y: 60, w: 1630, h: 620 }, 0);
    await s.highlight({ x: 660, y: 62, w: 440, h: 32 }, 1.6, 3);
    await s.move(controls.getByLabel("Caută în text"), 1, { x: 0.3 });
    await s.click(controls.getByLabel("Driver"), 1.2);
    await s.wait(0.5);
    await s.click(s.page.getByRole("option", { name: /^STAY/ }), 0.7);
    await s.page.waitForURL(/driver=STAY/);
    await s.wait(1);
    s.mark("search");
    await s.click(controls.getByLabel("Caută în text"), 0.9, { x: 0.3 });
    await s.type("semnal", 110);
    await s.page.keyboard.press("Enter");
    await s.page.waitForURL(/q=semnal/);
    await s.wait(1);
    s.mark("open");
    const row = s.page.getByRole("row").filter({ hasText: "Ieftin e." });
    await s.click(row, 0.9, { x: 0.35 });
    await s.wait(0.5);
    await s.shot({ x: 270, y: 230, w: 1300, h: 500 }, 0);
    await s.move({ x: 700, y: 520, w: 10, h: 10 }, 0.8);
    await s.wait(3);
  },
};

const ask: Scenario = {
  name: "08-ask",
  url: "/intreaba",
  async play(s) {
    const input = s.page.getByLabel("Întrebarea ta");
    await s.wait(0.8);
    s.mark("question");
    await s.shot({ x: 270, y: 110, w: 1640, h: 620 }, 0);
    await s.click(input, 0.8, { x: 0.15 });
    // One of the four saved questions: in DEMO_MODE it is answered from ask_cache, without calling Claude.
    await s.type("Care operator are cel mai bun sentiment la calitatea rețelei mobile?", 42);
    await s.wait(0.3);
    await s.click(s.page.getByRole("button", { name: "Întreabă", exact: true }), 0.8);
    const sql = s.page.getByText("Vezi interogarea SQL");
    await sql.waitFor();
    await s.wait(0.3);
    s.mark("answer");
    const answer = s.page.locator('[data-slot="card"]').last();
    await s.shot(CONTENT, 0);
    await s.move(answer, 0.9, { x: 0.35, y: 0.25 });
    await s.wait(3);
    s.mark("quotes");
    await s.scrollTo(sql, 1.2, 420);
    await s.wait(0.8);
    s.mark("sql");
    await s.click(sql, 0.8, { x: 0.3 });
    await s.wait(0.3);
    const code = s.page.locator("pre");
    await s.scrollTo(code, 0.9, 520);
    await s.highlight(code, 2.4);
    await s.wait(2.4);
  },
};

const quality: Scenario = {
  name: "09-quality",
  url: "/calitate",
  async play(s) {
    const card = (title: string) =>
      s.page.locator('[data-slot="card"]').filter({ has: s.page.getByRole("heading", { name: title }) });
    await s.wait(1);
    s.mark("sources");
    await s.shot({ x: 270, y: 215, w: 1630, h: 380 }, 0);
    await s.move({ x: 1000, y: 350, w: 20, h: 20 }, 0.9);
    await s.move({ x: 1000, y: 500, w: 20, h: 20 }, 1.6);
    await s.wait(1.2);
    s.mark("gold");
    const gold = card("Acuratețe pe gold set");
    await s.scrollTo(gold, 1.4, 24);
    await s.shot(CONTENT, 0);
    const last = gold.getByRole("cell", { name: /peste țintă/ });
    await s.move(last.last(), 0.9, { x: 0.75 });
    const top = await s.box(gold.getByRole("columnheader").nth(4));
    const bottom = await s.box(gold.getByRole("row").nth(6));
    await s.highlight({ x: top.x + 90, y: top.y, w: top.w - 80, h: bottom.y + bottom.h - top.y }, 2.4, 2);
    await s.wait(2.6);
    s.mark("cost");
    const cost = card("Cost Claude");
    await s.scrollTo(cost, 1.4, 24);
    await s.shot(cost, 30);
    await s.move(cost, 0.8, { x: 0.2, y: 0.6 });
    await s.wait(2.4);
  },
};

const rag: Scenario = {
  name: "10-rag",
  url: "/intreaba",
  async play(s) {
    const input = s.page.getByLabel("Întrebarea ta");
    await s.wait(0.5);
    s.mark("question");
    await s.shot({ x: 270, y: 110, w: 1640, h: 620 }, 0);
    await s.click(input, 0.7, { x: 0.15 });
    // A saved answer (ask_cache): the SQL found nothing, the examples come from the semantic search.
    await s.type("Ce probleme apar la portarea numărului?", 42);
    await s.wait(0.2);
    await s.click(s.page.getByRole("button", { name: "Întreabă", exact: true }), 0.7);
    await s.page.getByText("Vezi interogarea SQL").waitFor();
    await s.wait(0.2);
    s.mark("answer");
    const answer = s.page.getByText(/^Interogarea nu a găsit mențiuni/);
    await s.shot({ x: 270, y: 350, w: 980, h: 551 }, 0);
    await s.highlight(answer, 3, 10);
    await s.move(answer, 0.8, { x: 0.55, y: 0.6 });
    await s.wait(2.2);
    s.mark("quotes");
    const quotes = s.page.getByRole("list").filter({ has: s.page.locator("blockquote") });
    await s.shot(CONTENT, 0);
    await s.highlight(quotes, 2.6, 8);
    await s.move(quotes, 0.9, { x: 0.5, y: 0.55 });
    await s.wait(2);
  },
};

export const SCENARIOS = [overview, matrix, retention, migration, geography, alerts, explorer, ask, quality, rag];
