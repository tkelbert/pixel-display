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
| **Mail** (5 s) | Gmail unread count for the configured query and latest sender (IMAP, cached 3 min) |
| **Next** (5 s) | next calendar event from ICS files/URL, Evolution or Thunderbird's cached calendars |
| **Room** (5 s) | UVC camera luma (dark/dim/bright) and motion presence |
| **AI usage** (4 × 5 s: Claude, Antigravity, OpenAI, DeepSeek) | 5-hour tokens with usage bar, 7-day tokens, estimated value; DeepSeek account balance; OpenAI official plan limits in the remote UI |

Refreshed every 70 s (one full 60 s cycle plus buffer) so the clock and stats stay current.
AI usage comes from `~/api_analyzer/ai-usage/ai-usage --json` + `--nav --json`
(refreshed every 60 s, cached); the same normalized data is exposed in `/status` as
`ai_usage` and rendered as cards in the pixelbridge remote UI.

## Mail query

By default the Mail page counts `is:unread is:important newer_than:14d` via Gmail's
`X-GM-RAW` IMAP extension, so a huge historical inbox doesn't peg the display at 99+.
Override with `PIXELNOC_GMAIL_QUERY` (any Gmail search syntax). Falls back to plain
`UNSEEN` if the Gmail extension is unavailable.

## Calendar and meeting alerts

Calendar sources, in order:
- `PIXELNOC_ICS_FILES`: colon-separated paths/globs (default `~/pixelnoc/calendar.ics`
  plus Evolution's local calendar file)
- `PIXELNOC_ICS_URL`: e.g. a Google Calendar secret iCal URL or an ICS subscription
- Thunderbird's cached calendars: `~/.thunderbird/*/calendar-data/cache.sqlite`
  (picked up automatically; refreshed when Thunderbird syncs)

Meeting alerts: when an event starts within `PIXELNOC_ALERT_MINUTES` (default 10), the
daemon posts a priority-9 bell notification (`<summary> in N min`, 12 s) through
pixelbridge's notification hub. It runs even while Desk NOC is paused or yielding, skips
alerts while the display is BLE-disconnected so they never fire stale, and persists
already-alerted events in `~/pixelnoc/alerted.json` so restarts don't double-alert.
Disable with `PIXELNOC_ALERT_DISABLE=1`; tune `PIXELNOC_ALERT_MINUTES`,
`PIXELNOC_ALERT_PRIORITY`, `PIXELNOC_ALERT_SECONDS`.

## Important mail alert

Polls the configured Gmail query every 60s; the first poll baselines the latest message
ID in `~/pixelnoc/email_seen.json`. When a new unread message matches the query and the
count is above zero, it sends a priority-7 `mail` notification (`Mail: sender: subject`).
Disable with `PIXELNOC_EMAIL_ALERT=0`; tune `PIXELNOC_EMAIL_ALERT_POLL` (default 60).

## Runtime automation toggles

`POST /automation` (`{"auto_brightness":false,"music":true}`) on the control API lets the
remote UI pause/resume the presence auto-brightness and music-to-mic-sync automations
without restarting the daemon. Status exposes `automation` and the effective flags.

## GitHub notifications

Polls GitHub unread notifications every `PIXELNOC_GITHUB_POLL` seconds (default 60).
First run records the current list silently in `~/pixelnoc/github_seen.json`; new
notifications after that trigger a priority-6 `chat` notification (`GitHub repo: title`,
or `GitHub: N new notifications`). Uses `PIXELNOC_GITHUB_TOKEN` if set, otherwise the
logged-in `gh api` CLI. Disable with `PIXELNOC_GITHUB_ENABLE=0`.

## Music → native mic sync

While desktop audio is playing (detected via PipeWire/PulseAudio `pactl list sink-inputs`
plus actual signal level sampled from the sink monitor with `parec`; an idle uncorked
stream like `fluidsynth.service` is silent and ignored; two consecutive 4 s polls),
Desk NOC pauses the dashboard and puts the display into the
display's own microphone music-sync scene (`/music action=scene`, holding the display
via `/hold` while refreshing the hold every 20 s). When audio stops it clears the hold and
restores the NOC loop immediately. Env: `PIXELNOC_MUSIC_ENABLE` (default 1),
`PIXELNOC_MUSIC_SCENE_TYPE` (1), `PIXELNOC_MUSIC_SENSITIVITY` (60),
`PIXELNOC_MUSIC_POLL_SECONDS` (4).

## Presence-aware brightness

Every 4 s the UVC camera frame drives auto-brightness: dark room (luma ≤ 22 for 15 s) or
no motion for 10 min dims the display to `PIXELNOC_DIM_LEVEL` (8); light or motion wakes
it to `PIXELNOC_BRIGHT_LEVEL` (45). Skips while music scene is active or the camera is
busy/errored. Env: `PIXELNOC_AUTO_BRIGHTNESS`, `PIXELNOC_DARK_LUMA`, `PIXELNOC_DARK_DELAY`,
`PIXELNOC_EMPTY_DELAY`, `PIXELNOC_BRIGHT_LEVEL`, `PIXELNOC_DIM_LEVEL`.

## Config (env, on the desktop unit; `.env` is loaded by the service)

| Variable | Default | Meaning |
|---|---|---|
| `PIXELNOC_LLAMASWAP_URL` | `http://127.0.0.1:8096` | llama-swap URL (desktop tunnel to laptop `:8090`) |
| `PIXELNOC_GMAIL_USER` / `PIXELNOC_GMAIL_APP_PASSWORD` | — | Gmail IMAP unread summary (optional) |
| `PIXELNOC_GMAIL_QUERY` | `is:unread is:important newer_than:14d` | Gmail search used for the unread count |
| `PIXELNOC_ICS_FILES` | `~/pixelnoc/calendar.ics:...evolution...calendar.ics` | colon-separated ICS paths/globs |
| `PIXELNOC_ICS_URL` | — | optional ICS URL |
| `PIXELNOC_ALERT_MINUTES` | `10` | meeting alert lead time in minutes (0 disables) |
| `PIXELNOC_ALERT_DISABLE` | — | set `1` to turn meeting alerts off |
| `PIXELNOC_GITHUB_TOKEN` | — | GitHub API token (falls back to `gh api`) |
| `PIXELNOC_GITHUB_POLL` / `PIXELNOC_GITHUB_ENABLE` | `60` / on | notification poll seconds / off switch |
| `PIXELNOC_MUSIC_ENABLE` | on | replace dashboard with mic sync while audio plays |
| `PIXELNOC_AUTO_BRIGHTNESS` | on | camera-driven dim/wake brightness |
| `PIXELNOC_EMAIL_ALERT` / `PIXELNOC_EMAIL_ALERT_POLL` | on / `60` | new important-unread notification |
| `PIXELNOC_AI_USAGE_ENABLE` | on | show AI plan usage pages |
| `PIXELNOC_AI_USAGE_CMD` | `~/api_analyzer/ai-usage/ai-usage` | ai-usage CLI used for subscription usage |
| `PIXELNOC_AI_USAGE_POLL` | `60` | seconds between ai-usage refreshes |
| `PIXELNOC_CAMERA` | `/dev/video0` | UVC camera for the Room page |
| `PIXELNOC_PAGE_SECONDS` | `5` | seconds per page |
| `PIXELNOC_REFRESH_SECONDS` | `70` | dashboard refresh interval |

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

`PIXELNOC_PAGE_SECONDS` (5), `PIXELNOC_REFRESH_SECONDS` (65), `PIXELNOC_YIELD_SECONDS` (15),
`PIXELNOC_WEATHER_TTL` (900), `PIXELNOC_PORT` (8792), `PIXELBRIDGE_URL`.

## Files

- `pixelnoc/fonts.py` — 3×5 (`F3`) and 5×7 (`F5`) pixel fonts
- `pixelnoc/render.py` — 32×32 page renderers (clock, system, weather icons, host) + GIF builder
- `pixelnoc/collect.py` — CPU/RAM/GPU/disk/uptime + wttr.in weather collectors
- `pixelnoc/core.py` — `NocDaemon` loop (queue, yield logic, refresh)
- `pixelnoc/server.py` / `cli.py` — control API + CLI
