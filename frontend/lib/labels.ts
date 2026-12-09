import { COUNTY_OPTIONS, SOURCE_OPTIONS } from "@/lib/filters";

// Category labels and order copied from backend/config/taxonomy.yaml (`categories`).
// The API returns only keys; keep this list in sync with the taxonomy.
export const CATEGORY_LABELS: ReadonlyArray<readonly [key: string, label: string]> = [
  ["pricing", "Preț"],
  ["network_quality", "Calitatea rețelei mobile"],
  ["internet_quality", "Calitatea internetului"],
  ["customer_care", "Customer care"],
  ["loyalty_benefits", "Beneficii de loialitate"],
  ["trust", "Încredere"],
  ["contract_flexibility", "Flexibilitate contractuală"],
  ["billing", "Facturare"],
  ["commercial_offers", "Oferte comerciale"],
  ["roaming", "Roaming"],
  ["convergence", "Pachete convergente"],
  ["digital_experience", "Experiență digitală"],
  ["convenience", "Comoditate"],
  ["family_social", "Familie și recomandări"],
  ["installation_support", "Instalare și intervenții"],
];

export function categoryLabel(key: string): string {
  return CATEGORY_LABELS.find(([k]) => k === key)?.[1] ?? key;
}

const BRAND_LABELS: Record<string, string> = {
  orange: "Orange",
  yoxo: "YOXO",
  digi: "Digi",
  vodafone: "Vodafone",
  telekom: "Telekom (preluat)",
  other: "Alt operator",
  unknown: "Nespecificat",
};

export function brandLabel(id: string): string {
  return BRAND_LABELS[id] ?? id;
}

export function sourceLabel(id: string): string {
  return SOURCE_OPTIONS.find((source) => source.id === id)?.label ?? id;
}

export function countyLabel(code: string): string {
  return COUNTY_OPTIONS.find((county) => county.id === code)?.label ?? code;
}

// Drivers (docs/ARHITECTURE.md §6, the convention of prompt v2), in plain Romanian. PUSH is any complaint;
// the intention to leave is `churn_intent` and `migration_*`, never a driver.
export const DRIVER_LABELS: ReadonlyArray<readonly [key: string, label: string]> = [
  ["PUSH", "Plângere"],
  ["PULL", "Motiv de alegere"],
  ["STAY", "Client mulțumit"],
  ["BARRIER", "Obstacol la schimbare"],
  ["NONE", "Fără legătură cu alegerea"],
];

export function driverLabel(key: string): string {
  return DRIVER_LABELS.find(([k]) => k === key)?.[1] ?? key;
}

const KNOWN_SERIES = new Set(["orange", "yoxo", "digi", "vodafone", "telekom"]);

/** Brand colour for a data series; neutral grey for anything that is not one of our brands. */
export function seriesColor(brand: string): string {
  return KNOWN_SERIES.has(brand) ? brandColor(brand) : "#737373";
}

/** CSS variable carrying the brand colour (data series only). */
export function brandColor(brand: string): string {
  return `var(--brand-${brand})`;
}
