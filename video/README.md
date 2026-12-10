# Demo videos

Short videos of every screen of Port Me Happy!, recorded from the real app (snapshot data, `DEMO_MODE`) and edited in Remotion. Output: one MP4 per screen and `showreel.mp4`, all 1920×1080 at 30 fps, without sound.

`out/`, `recordings/` and `node_modules/` are not in git: on a fresh clone, record first, then render.

## Render again (recordings already on disk)

```bash
cd video
npm run build                       # all: out/01-overview.mp4 … out/10-rag.mp4, out/showreel.mp4
npm run build -- Showreel Geography # only these compositions
npm run dev                         # preview in Remotion Studio, port 3210
```

## Record again

Needs `ffmpeg` on the PATH, and the app running on its own ports (web 3200, API 8200). No keys and no worker.

```bash
# one time
cd video && npm ci && PLAYWRIGHT_BROWSERS_PATH=0 npx playwright install chromium

# terminal 1: API in demo mode, from data/snapshots
.venv/Scripts/python -X utf8 video/capture/serve_api.py

# terminal 2: web
cd frontend
NEXT_PUBLIC_API_URL=http://localhost:8200/api API_INTERNAL_URL=http://127.0.0.1:8200/api npm run build
API_INTERNAL_URL=http://127.0.0.1:8200/api npx next start -p 3200

# terminal 3
cd video
PLAYWRIGHT_BROWSERS_PATH=0 npm run capture                 # all the screens
PLAYWRIGHT_BROWSERS_PATH=0 npm run capture -- 05-geography # one of them
```

## Where things are

| File | What it holds |
|---|---|
| `capture/scenarios.ts` | what happens on camera, screen by screen |
| `capture/recorder.ts` | the recorder: the video plus a `.json` track with the pointer, clicks, zooms and outlines |
| `src/features.ts` | titles, captions and the part of each recording used in the showreel |
| `src/RagScene.tsx`, `src/data/rag.json` | the semantic search clip: the recording, then the map of meaning. The distances are the real ones, computed by the app for that question |
| `src/Recording.tsx`, `src/camera.ts` | zoom, outlines and pointer, drawn from the track |
| `src/Showreel.tsx`, `src/Cards.tsx` | the montage, with its opening and closing cards |

## The presentation

`presentation/index.html` is the deck: 18 slides, one file, no internet needed. Open it in Chrome and press F for full screen.

| Key | What it does |
|---|---|
| arrows, Space, Page Up / Down, wheel, swipe | move between slides |
| Home / End | first / last slide |
| click on a video | enlarge it; Esc puts it back |
| E | edit the texts; Ctrl+S downloads the changed page |

The clips shown in the deck are in `presentation/videos/`. After rendering new ones, copy them there:

```bash
cp video/out/*.mp4 presentation/videos/
```

The figures on the slides come from the snapshot `voc_20261209T213015Z`; the portability chart on slide 4 uses the yearly ANCOM reports. When the snapshot changes, record and render again, then update the figures.

When choosing what to film: real data only, no names of people on screen, nothing from Softpedia, and never press „Refresh live” (the recorder blocks it).

Geist is under the SIL Open Font License. Remotion is free for teams of up to three people.
