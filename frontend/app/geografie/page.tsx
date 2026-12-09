import type { Metadata } from "next";

import { ScreenPage } from "@/components/screen";

export const metadata: Metadata = { title: "Geografie" };

export default function Page() {
  return <ScreenPage path="/geografie" />;
}
