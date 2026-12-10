import { continueRender, delayRender } from "remotion";

import sansUrl from "./fonts/Geist-Variable.woff2";

/** Geist, the dashboard's font, bundled with the project: nothing is downloaded while rendering. */
export const SANS = "Geist";

const handle = delayRender("Loading Geist");
const face = new FontFace(SANS, `url(${sansUrl}) format("woff2")`, { weight: "100 900" });
face
  .load()
  .then(() => {
    document.fonts.add(face);
    continueRender(handle);
  })
  .catch((error: unknown) => {
    throw new Error(`Geist did not load: ${String(error)}`);
  });
