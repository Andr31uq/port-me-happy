import type { Metadata } from "next";

import { ScreenPage } from "@/components/screen";

export const metadata: Metadata = { title: "Matrice competitivă" };

export default function Page() {
  return <ScreenPage path="/competitie" />;
}
