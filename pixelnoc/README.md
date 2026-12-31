# pixelnoc

**Desk NOC** — an always-on mini status dashboard for the 32×32 iDotMatrix pixel display.

Renders all pages into one looping animated GIF (`source: pixelnoc`) and uploads it to
`pixelbridge` (the display plays the pages autonomously using GIF frame durations):

| Page | Shows |
|---|---|
| **Clock** (5 s, blinking colon) | big `HH:MM`, date `MM/DD`, weekday |
| **System** (5 s) | CPU / GPU / RAM usage bars with % |
| **Weather** (5 s) | condition icon, big temp °F, H/L (from wttr.in, cached 15 min) |
| **Host** (5 s) | uptime + disk usage bar |
| **Local LLM** (5 s) | llama-swap state via the laptop tunnel (`http://127.0.0.1:8096/running`) |
| **Mail** (5 s) | Gmail unread count and latest sender (IMAP, cached 3 min) |
| **Next** (5 s) | next calendar event from ICS files/URL and time to it |
| **Room** (5 s) | UVC camera luma (dark/dim/bright) and motion presence |

Refreshed every 50 s (one full 40 s cycle plus buffer) so the clock and stats stay current.

## Config (env, on the desktop unit; `.env` is loaded by the service)

| Variable | Default | Meaning |
|---|---|---|
| `PIXELNOC_LLAMASWAP_URL` | `http://127.0.0.1:8096` | llama-swap URL (desktop tunnel to laptop `:8090`) |
| `PIXELNOC_GMAIL_USER` / `PIXELNOC_GMAIL_APP_PASSWORD` | — | Gmail IMAP unread summary (optional) |
| `PIXELNOC_ICS_FILES` | `~/pixelnoc/calendar.ics` | colon-separated ICS paths/globs |
| `PIXELNOC_ICS_URL` | — | optional ICS URL |
| `PIXELNOC_CAMERA` | `/dev/video0` | UVC camera for the Room page |
| `PIXELNOC_PAGE_SECONDS` | `5` | seconds per page |
| `PIXELNOC_REFRESH_SECONDS` | `50` | dashboard refresh interval |

## Notifications

`pixelnoc notify "build passed"` queues a native scrolling text message (via `pixelbridge /text`)
that plays for ~10 s (configurable), then the dashboard resumes.

## Priority / coexistence

- **Manual commands / pixelart (`--hold`)**: NOC yields while an external `pixelbridge`
  command is fresh (15 s) or a hold is active, then resumes.
- **Desk NOC active** ⇒ Pixel Pet stays away (NOC pushes update `last_noc_ts`; pet waits 25 s after last NOC push).
- **`pixelnoc pause`** ⇒ NOC stops pushing; Pixel Pet returns in ~25 s. `pixelnoc resume` brings NOC back.
- NOC and Pixel Pet pushes don't count as "external" for each other's lock accounts.

## Usage

```sh
PN=~/pixelnoc/.venv/bin/pixelnoc
$PN status                # pretty summary (or --json)
$PN notify "laundry done" --duration 12
$PN pause / resume / refresh / clear
$PN preview /tmp/noc.png  # render the pages locally to a PNG sheet
```

Control API: `http://127.0.0.1:8792` — `GET /status`, `POST /notify {"text","duration"}`,
`POST /pause`, `/resume`, `/refresh`, `/clear`.

From another machine (e.g. laptop):
```sh
pp-cli run --peer pp-desktop-ts -- '~/pixelnoc/.venv/bin/pixelnoc notify "hello from laptop"'
pp-cli run --peer pp-desktop-ts -- '~/pixelnoc/.venv/bin/pixelnoc pause'
```

## Config (env, on the desktop unit)

`PIXELNOC_PAGE_SECONDS` (6), `PIXELNOC_REFRESH_SECONDS` (48), `PIXELNOC_YIELD_SECONDS` (15),
`PIXELNOC_WEATHER_TTL` (900), `PIXELNOC_PORT` (8792), `PIXELBRIDGE_URL`.

## Files

- `pixelnoc/fonts.py` — 3×5 (`F3`) and 5×7 (`F5`) pixel fonts
- `pixelnoc/render.py` — 32×32 page renderers (clock, system, weather icons, host) + GIF builder
- `pixelnoc/collect.py` — CPU/RAM/GPU/disk/uptime + wttr.in weather collectors
- `pixelnoc/core.py` — `NocDaemon` loop (queue, yield logic, refresh)
- `pixelnoc/server.py` / `cli.py` — control API + CLI
