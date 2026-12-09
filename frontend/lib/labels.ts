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

/** CSS variable carrying the brand colour (data series only). */
export function brandColor(brand: string): string {
  return `var(--brand-${brand})`;
}
