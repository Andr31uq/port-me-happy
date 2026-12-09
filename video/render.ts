/** npm run build -- [ids…]: renders every composition (or only those named) into out/. */
import { spawnSync } from "node:child_process";

import { FEATURES } from "./src/features";

const wanted = process.argv.slice(2).map((id) => id.toLowerCase());
const jobs = [...FEATURES.map((f) => ({ id: f.id, file: f.clip })), { id: "Showreel", file: "showreel" }].filter(
  ({ id }) => wanted.length === 0 || wanted.includes(id.toLowerCase())
);

function remotion(...args: string[]) {
  const done = spawnSync(`npx remotion ${args.join(" ")}`, { stdio: "inherit", shell: true });
  if (done.status !== 0) process.exit(done.status ?? 1);
}

remotion("bundle", "--out-dir=.bundle");
for (const { id, file } of jobs) remotion("render", ".bundle", id, `out/${file}.mp4`, "--log=warn");
