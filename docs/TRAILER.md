# Product trailer

A short silent video (88 s, 1920x1080, 30 fps) built **only from real captures of the running app**, plus title cards and
burned-in captions. It plays on the guide home page and at the top of the tutorial (Guide, "Watch the trailer"). No voiceover, no
music, no mock-ups, no invented numbers or names: every scene is a Playwright screenshot of the real app (dark theme, data-theme
asserted), and the numbers in the captions are rule ids that appear in those screenshots.

> The trailer was filmed at 1680 px width because of a top-bar overlap at 1920 px; it may be re-filmed after the fix on branch fix/header-width (commit f568865) merges.

What it says at the end, and why it is true: "Rule-checked. Not structural analysis. Not airworthiness certification." and "Rule
values are placeholders until your engineers release real ones" (every rule file shipped today is PLACEHOLDER; the Rules chip says so).

## Files

| File | What it is |
|---|---|
| `frontend/public/trailer/dronecad-trailer.mp4` | H.264 High, yuv420p, `+faststart`, no audio track |
| `frontend/public/trailer/dronecad-trailer.webm` | VP9, same picture (Chromium builds without H.264, such as Playwright's, need it) |
| `frontend/public/trailer/dronecad-trailer.vtt` | the captions as WebVTT, the `<track>` of the player |
| `frontend/public/trailer/dronecad-trailer-poster.jpg` | poster frame |
| `scripts/make_trailer.sh` | the whole build, one command |
| `scripts/trailer/scenes.json` | the storyline: order, duration, caption, camera move of every clip |
| `scripts/trailer/capture.cjs` | Playwright: builds the demo project, runs a real wing through the app, takes the screenshots |
| `scripts/trailer/overlays.cjs` | renders caption bars and the title / end cards with the app's own fonts (Barlow, Barlow Condensed, JetBrains Mono from `@fontsource`; nothing is downloaded) |
| `scripts/trailer/render.py` | sub-pixel crops with ease in / out, cross-fades, ffmpeg encode, VTT, poster, webm |

Vite copies `frontend/public/` into `frontend/dist/`; the backend serves `dist` (with HTTP range requests, so seeking works) and
`desktop/dronecad.spec` bundles all of `frontend/dist`, so the video works offline in the Windows desktop app and in the Docker image.

## Storyline

Title card; upload; confirm; assembly and materials (auto-assign preview); generate; 3D viewer; rule check with rule ids; balance
before and after a battery; bay, canopy and fit-check; harness and keep-out; mounts and recovery; release needs a named second
person; export; end card. Captions are in `scenes.json`; the scene order, durations and zoom targets are there too.

## Rebuild

```
scripts/make_trailer.sh                # fresh server, capture, render, copy into frontend/public/trailer (about 10-20 minutes)
scripts/make_trailer.sh --render-only  # keep the captures in build/trailer, only re-render (captions, timing, camera)
scripts/make_trailer.sh --draft        # fast low-quality render into build/trailer/draft, to check timing
```

Needs `ffmpeg`, `python3` with `numpy` and `Pillow`, node with `playwright` and chromium (set `NODE_PATH` if playwright is not
installed in the repo), the backend virtualenv (`PYTHON=/path/to/python`), and the frontend dependencies. The script starts its own
backend with `DRONECAD_AUTH=local` (the desktop mode, so the release workflow is available), a throw-away state directory and
`JOB_BACKEND=thread`, builds the demo project through the app's own button endpoint, and stops the server when it ends.

**Rebuild it whenever a screen it shows changes** (a renamed button, a new tab, a changed rule id). `capture.cjs` finds buttons by
their visible names and the demo steps by the ids in `/api/demo-project/tour`, so a rename makes the capture fail loudly instead of
filming the wrong thing. After a rebuild, look at frames (below) before committing: `ffmpeg -ss 30 -i dronecad-trailer.mp4 -frames:v 1 f.png`.

## Notes and limits

- The captures are 1680x788 CSS pixels at scale 2.5 (the shape of the picture area above the 180 px caption bar). 1680 px is
  deliberate: at 1920 px wide the app's top bar overlaps (the dark / light switch lands on the Trash link; seen when this trailer was
  first captured), so the trailer is filmed at a width where the top bar is intact. Re-check this when the top bar changes.
- The caption bar sits below the picture, so no caption ever covers the app.
- The trailer shows sample data: the demo project (labelled DEMO, illustrative) and the sample files in `samples/`. The materials used
  for the auto-assign preview are the EXAMPLE rows of `samples/demo/EXAMPLE_materials.csv`.
- Size: the committed files are a few MB (mp4 and webm are tuned with CRF 27 and 36). Keep the total under about 15 MB.
- Not covered: audio description (there is no audio), translated captions, and the light theme (the trailer is dark only).
