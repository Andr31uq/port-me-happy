import type { Metadata } from "next";

import { ScreenPage } from "@/components/screen";

export const metadata: Metadata = { title: "Rămân / Pleacă" };

export default function Page() {
  return <ScreenPage path="/retentie" />;
}
