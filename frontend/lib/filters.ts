// Global filters: the URL is the single source of truth (ARHITECTURE §10, "Convenții comune").
// Names match the API query: from, to (YYYY-MM-DD), brands, sources (comma separated), county (code).
// A missing parameter means "all".

export type Option = { id: string; label: string };

export const BRAND_OPTIONS: readonly Option[] = [
  { id: "orange", label: "Orange" },
  { id: "yoxo", label: "YOXO" },
  { id: "digi", label: "Digi" },
  { id: "vodafone", label: "Vodafone" },
];

// Ids mirror `SOURCES` in backend/db/models.py.
export const SOURCE_OPTIONS: readonly Option[] = [
  { id: "youtube", label: "YouTube" },
  { id: "reddit", label: "Reddit" },
  { id: "trustpilot", label: "Trustpilot" },
  { id: "google_maps", label: "Google Maps" },
  { id: "facebook", label: "Facebook" },
  { id: "instagram", label: "Instagram" },
  { id: "brand24", label: "Brand24" },
  { id: "softpedia", label: "Softpedia" },
];

// Codes and names mirror `properties.code` / `properties.name` in public/geo/ro_counties.geojson.
export const COUNTY_OPTIONS: readonly Option[] = [
  { id: "AB", label: "Alba" },
  { id: "AG", label: "Argeș" },
  { id: "AR", label: "Arad" },
  { id: "B", label: "București" },
  { id: "BC", label: "Bacău" },
  { id: "BH", label: "Bihor" },
  { id: "BN", label: "Bistrița-Năsăud" },
  { id: "BR", label: "Brăila" },
  { id: "BT", label: "Botoșani" },
  { id: "BV", label: "Brașov" },
  { id: "BZ", label: "Buzău" },
  { id: "CJ", label: "Cluj" },
  { id: "CL", label: "Călărași" },
  { id: "CS", label: "Caraș-Severin" },
  { id: "CT", label: "Constanța" },
  { id: "CV", label: "Covasna" },
  { id: "DB", label: "Dâmbovița" },
  { id: "DJ", label: "Dolj" },
  { id: "GJ", label: "Gorj" },
  { id: "GL", label: "Galați" },
  { id: "GR", label: "Giurgiu" },
  { id: "HD", label: "Hunedoara" },
  { id: "HR", label: "Harghita" },
  { id: "IF", label: "Ilfov" },
  { id: "IL", label: "Ialomița" },
  { id: "IS", label: "Iași" },
  { id: "MH", label: "Mehedinți" },
  { id: "MM", label: "Maramureș" },
  { id: "MS", label: "Mureș" },
  { id: "NT", label: "Neamț" },
  { id: "OT", label: "Olt" },
  { id: "PH", label: "Prahova" },
  { id: "SB", label: "Sibiu" },
  { id: "SJ", label: "Sălaj" },
  { id: "SM", label: "Satu Mare" },
  { id: "SV", label: "Suceava" },
  { id: "TL", label: "Tulcea" },
  { id: "TM", label: "Timiș" },
  { id: "TR", label: "Teleorman" },
  { id: "VL", label: "Vâlcea" },
  { id: "VN", label: "Vrancea" },
  { id: "VS", label: "Vaslui" },
];

export type GlobalFilters = {
  from: string | null;
  to: string | null;
  brands: string[];
  sources: string[];
  county: string | null;
};

export const EMPTY_FILTERS: GlobalFilters = {
  from: null,
  to: null,
  brands: [],
  sources: [],
  county: null,
};

type ParamsLike = { get(name: string): string | null };

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function parseDate(value: string | null): string | null {
  if (!value || !DATE_RE.test(value)) return null;
  return Number.isNaN(Date.parse(`${value}T00:00:00Z`)) ? null : value;
}

/** Keeps only known ids, in canonical order. */
function parseList(value: string | null, allowed: readonly Option[]): string[] {
  if (!value) return [];
  const wanted = value.split(",");
  return allowed.map((o) => o.id).filter((id) => wanted.includes(id));
}

export function parseFilters(params: ParamsLike): GlobalFilters {
  const county = params.get("county");
  return {
    from: parseDate(params.get("from")),
    to: parseDate(params.get("to")),
    brands: parseList(params.get("brands"), BRAND_OPTIONS),
    sources: parseList(params.get("sources"), SOURCE_OPTIONS),
    county: county && COUNTY_OPTIONS.some((c) => c.id === county) ? county : null,
  };
}

/** Query string without "?"; omitted parameters mean "all". Example: `brands=orange,digi&county=BC`. */
export function filtersToSearch(filters: GlobalFilters): string {
  const params = new URLSearchParams();
  if (filters.from) params.set("from", filters.from);
  if (filters.to) params.set("to", filters.to);
  if (filters.brands.length) params.set("brands", filters.brands.join(","));
  if (filters.sources.length) params.set("sources", filters.sources.join(","));
  if (filters.county) params.set("county", filters.county);
  // Keep commas readable in the URL.
  return params.toString().replace(/%2C/g, ",");
}

/** How many counties the Geografie screen compares; the API refuses any other number. */
export const COMPARE_MIN = 2;
export const COMPARE_MAX = 4;

/** Counties in the page parameter `compare=B,CJ,IS`, in the order they were chosen; unknown codes are dropped. */
export function parseCompare(value: string | null): string[] {
  const known = (value ?? "").split(",").filter((code) => COUNTY_OPTIONS.some((c) => c.id === code));
  return [...new Set(known)].slice(0, COMPARE_MAX);
}

export function hasActiveFilters(filters: GlobalFilters): boolean {
  return filtersToSearch(filters) !== "";
}
