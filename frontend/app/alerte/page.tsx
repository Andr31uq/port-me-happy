import type { Metadata } from "next";

import { ScreenPage } from "@/components/screen";

export const metadata: Metadata = { title: "Alerte" };

export default function Page() {
  return <ScreenPage path="/alerte" />;
}
