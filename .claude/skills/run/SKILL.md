---
name: run
description: Launch and drive the OceanECO frontend (Nuxt UI/MapboxGL + FastAPI) for this docker-compose project to visually verify UI changes. Pass what changed and what to check as args; returns a short pass/fail report.
model: sonnet
context: fork
background: false
---

# Running this app

## Budget
- Start with the `curl` smoke check; run `docker ps` / `docker compose up` only if it fails.
- Write one driver script: copy `scripts/example-drive.cjs` to the scratchpad and edit it. Assert on DOM text and console errors inside the script; take at most 2 screenshots.
- Reply in under 10 lines: what you checked, pass/fail, screenshot paths.

This is a docker-compose project (see repo root `CLAUDE.md` for the full
service table). For frontend verification you only need the `front`
service.

## Dev server

The dev stack is usually already running:

```bash
docker ps --format '{{.Names}}\t{{.Ports}}'   # look for *-front-1 on 0.0.0.0:9010
```

If not, start it (must include `--env-file .env.dev` or ports fall back to
3000/4000 instead of the documented 9010/9011 — see
`feedback-docker-compose-env-file` memory):

```bash
docker compose -f docker-compose.dev.yml --env-file .env.dev up
```

Smoke check: `curl -sf http://localhost:9010 >/dev/null`.

## Drive it

**`chromium-cli` is NOT installed in this environment.** Don't spend a turn
checking `which chromium-cli` — it isn't there. Instead this repo has a
working Playwright-based driver already wired up:

```bash
source .claude/skills/run/scripts/resolve-playwright.sh   # resolves NODE_PATH for a cached playwright install
node .claude/skills/run/scripts/example-drive.cjs          # nav, select the first station, screenshot
```

`resolve-playwright.sh` finds the Playwright package cached under
`~/.npm/_npx/<hash>/node_modules/playwright` (left behind by a prior `npx
playwright ...` run) and exports `NODE_PATH` so a plain `node script.js` can
`require('playwright')` without a project-local install. Chromium/Firefox
binaries are already cached at `~/.cache/ms-playwright`. If that cache is
ever missing, the script falls back to `npx --yes playwright install
chromium` (needs network).

Write one-off driver scripts as plain Node + `require('playwright')` (see
`scripts/example-drive.cjs` as a template) — `chromium()`, `newPage()`,
`goto()`, `locator(...).click()`, `screenshot()`. No REPL/CLI tool needed.

### Gotchas

- **Left panel** (`controlPanel.vue` → `sensorInfo.vue`): instrument-kind tabs
  over one list. Rows are `.sensors__list .srow` (`role="button"`), the
  selected one is `.srow--on` and expands to `.srow__detail`. If the panel is
  hidden, the map toolbar's "Left panel" button toggles it.
- **Nuxt UI renders plain HTML/Reka UI**: select by role, label or text
  (`getByRole('button', { name: 'Details' })`), not by Tailwind classes.
- **Sensor markers are canvas-rendered, not DOM.** They're a MapboxGL GL
  symbol layer queried via `map.queryRenderedFeatures` on click
  (`useStationsInteraction.ts`), not `mapboxgl.Marker` DOM elements — you
  can't `page.click()` a CSS selector for a map pin. To exercise the
  map-click → `mainStore.selectedSensor` path without replicating Mapbox's
  Web Mercator pixel projection, it's usually sufficient to trigger the same
  store mutation via the sensor list instead (`sensorInfo.vue`'s
  `selectSensor()` and the map's `clickSensor()` in `useSensorMap.ts` both call
  `mainStore.selectSensor(id, depth)` — same reactive state, same
  downstream effects).
- **Testing scroll-into-view / off-screen behavior:** Playwright's
  `.click()` auto-scrolls the target into view *before* clicking, which
  masks whether the app's own `scrollIntoView` logic is what did the work.
  To isolate app-driven scrolling, dispatch the click without Playwright's
  actionability scroll:
  `await locator.evaluate(el => el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window})))`.
  The list's scroll container is `.sensors__list`.
- The frontend calls whatever `NUXT_PUBLIC_API_BASE_URL` in `.env.dev` names,
  normally the local API (`http://localhost:9011`). With that, console errors
  and API 500s are real; report them.
