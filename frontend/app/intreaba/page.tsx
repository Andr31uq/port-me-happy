import type { Metadata } from "next";

import { AskPanel } from "@/components/ask-panel";
import { ScreenPage } from "@/components/screen";
import { countyShapes, MAP_HEIGHT, MAP_WIDTH } from "@/components/viz/county-shapes";

export const metadata: Metadata = { title: "Întreabă datele" };

export default async function Page() {
  return (
    <ScreenPage path="/intreaba">
      <AskPanel shapes={await countyShapes()} viewBox={`0 0 ${MAP_WIDTH} ${MAP_HEIGHT}`} />
    </ScreenPage>
  );
}
