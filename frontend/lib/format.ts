// Romanian formatting helpers. Dates are shown in Europe/Bucharest (the API sends ISO 8601 UTC).
const TIME_ZONE = "Europe/Bucharest";

export const MIN_SAMPLE = 10;

/** Values with n below this threshold are shown dimmed ("eșantion mic"). */
export function isSmallSample(n: number | null | undefined): boolean {
  return n === null || n === undefined || n < MIN_SAMPLE;
}

export function formatInteger(value: number | null | undefined): string {
  if (value === null || value === undefined) return "n/a";
  return new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 0 }).format(value);
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return "n/a";
  return `${new Intl.NumberFormat("ro-RO", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value)}%`;
}

export function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat("ro-RO", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: TIME_ZONE,
  }).format(new Date(iso));
}

/**
 * A time window, e.g. "16–22 nov. 2026". Windows that run from midnight to midnight UTC (the daily and weekly
 * ones) are calendar days, so the end is the last day inside; any other window shows its hours.
 */
export function formatWindow(start: string, end: string): string {
  const from = new Date(start);
  const to = new Date(end);
  const midnight = /T00:00:00(\.0+)?Z$/;
  if (to > from && midnight.test(start) && midnight.test(end)) {
    return new Intl.DateTimeFormat("ro-RO", { dateStyle: "medium", timeZone: "UTC" }).formatRange(
      from,
      new Date(to.getTime() - 1)
    );
  }
  return `${formatDateTime(start)} – ${formatDateTime(end)}`;
}

/** How long before `now` something happened, e.g. "acum 16 zile", "acum 3 luni". */
export function formatAgo(iso: string, now: string): string {
  const hours = Math.max(0, (Date.parse(now) - Date.parse(iso)) / 3_600_000);
  const relative = new Intl.RelativeTimeFormat("ro-RO");
  if (hours < 24) return relative.format(-Math.floor(hours), "hour");
  const days = Math.floor(hours / 24);
  return days < 60 ? relative.format(-days, "day") : relative.format(-Math.floor(days / 30), "month");
}

/** Calendar date given as `YYYY-MM-DD` (no time zone shift), e.g. "31 dec. 2025". */
export function formatCalendarDate(value: string): string {
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("ro-RO", {
    dateStyle: "medium",
    timeZone: "UTC",
  }).format(date);
}

/** Month given as `YYYY-MM`, e.g. "nov. 2026". */
export function formatMonth(value: string): string {
  const date = new Date(`${value}-01T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("ro-RO", {
    month: "short",
    timeZone: "UTC",
    year: "numeric",
  }).format(date);
}

/** Millions with Romanian separators, e.g. "7,548 mil.". */
export function formatMillions(value: number): string {
  return `${new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 3 }).format(value)} mil.`;
}

/** Count with its noun, e.g. "1 mențiune", "5 mențiuni", "25 de mențiuni" (Romanian uses "de" from 20 up). */
export function formatCount(n: number, singular: string, plural: string): string {
  if (n === 1) return `1 ${singular}`;
  const lastTwo = Math.abs(n) % 100;
  const needsDe = Math.abs(n) >= 20 && (lastTwo === 0 || lastTwo >= 20);
  return `${formatInteger(n)} ${needsDe ? "de " : ""}${plural}`;
}

/** Sentiment in -1..1 with an explicit sign, e.g. "-0,45". */
export function formatSentiment(value: number | null | undefined): string {
  if (value === null || value === undefined) return "n/a";
  return new Intl.NumberFormat("ro-RO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
  }).format(value);
}

/** US dollars, e.g. "1,25 $"; small amounts keep four decimals so a real cost never reads as zero. */
export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "n/a";
  const digits = value !== 0 && Math.abs(value) < 0.1 ? 4 : 2;
  return `${new Intl.NumberFormat("ro-RO", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value)} $`;
}
