import { UrlTabs } from "@/components/url-tabs";
import type { Option } from "@/lib/filters";
import { brandColor } from "@/lib/labels";

/** One operator at a time, kept in the URL as `operator`. */
export function OperatorTabs({
  options,
  selected,
  allLabel,
}: {
  options: readonly Option[];
  /** Operator id; null = the "all" tab. */
  selected: string | null;
  /** Adds a first tab for all operators together. */
  allLabel?: string;
}) {
  return (
    <UrlTabs
      label="Operator"
      param="operator"
      selected={selected}
      tabs={[
        ...(allLabel ? [{ id: null, label: allLabel }] : []),
        ...options.map((o) => ({ id: o.id, label: o.label, color: brandColor(o.id) })),
      ]}
    />
  );
}
