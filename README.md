# pixel-display

Everything for the 32×32 iDotMatrix BLE LED pixel display (IDM `32*32XSP` board, `IDM-DBD7B8`):
the bridge daemon that owns the Bluetooth connection, the things that live on the screen,
and the laptop-side pixel art generator.

```
pixelbridge/   daemon + CLI + MCP server for the display (HTTP on 127.0.0.1:8787)
               also: notification hub, phone remote UI (/remote), native alarm/eco/music-sync/graffiti,
               slot management, Snake game, generative screensaver/art modes
pixelpet/      Mochi — ambient pixel cat that lives on the display (HTTP 8791)
pixelnoc/      Desk NOC — clock, system, weather, host, local LLM, mail, calendar, room and AI usage pages (HTTP 8792)
pixelcam/      live 32×32 mirror from the desktop's ESP32-S3 UVC camera, optional --face framing
pixelart/      laptop-side CLI: qwen-image → 32×32 pixel art → push over pp-cli
examples/      sample generated art (orange cat astronaut)
```

## Highlights

- **Notifications with priorities** — `pixelnotify "build done" --icon check --priority 8`
  (also `pixelbridge notify ...` and MCP tool `notify`). Higher priority preempts lower.
- **Remote UI (PWA)** — open `https://tom-ms-7d75.tail52a141.ts.net:8445/remote`
  (tailnet only, proxied to `127.0.0.1:8787` via `tailscale serve`) or install it to a phone
  home screen: live preview, notification form + history, brightness, pet/NOC controls,
  Snake D-pad, slot gallery upload/clear, alarm/eco editors, selfie button.
- **Native display features** — alarm slots, eco night dimming, mic music sync, graffiti
  pixel drawing, 12 persistent asset slots (clear/list).
- **Desk NOC pages** — clock, system, weather, host, local LLM status (via the laptop
  llama-swap tunnel on `:8096`), Gmail unread (important / recent by default), next calendar
  event (ICS/Evolution/Thunderbird calendars) with priority-9 meeting alerts 10 min before,
  room light/motion from the UVC camera, and AI plan usage (Claude Code, Antigravity,
  OpenAI Codex, DeepSeek) with visual usage bars.
- **AI usage tracker** — the remote UI shows 5-hour/7-day token usage, estimated value,
  DeepSeek balance, OpenAI official plan limits, daily bars and usage meters from
  `~/api_analyzer/ai-usage`.
- **Snake** — 16×16 grid in 2×2 blocks, playable from the remote UI, CLI (`pixelbridge snake`)
  or MCP tools (`snake_new`, `snake_step`, `snake_state`, `snake_stop`).
- **Generative screensavers** — eight animated 32×32 art modes (`starfield`, `matrix`,
  `fire`, `plasma`, `aurora`, `dvd`, `fireworks`, `ripples`) plus random/cycle playlists;
  start from the remote UI, CLI (`pixelbridge screensaver aurora`) or MCP tools. They hold
  the display while running and automatically yield to manual commands and notifications.
- **Face-centred pixel cam** — `pixelcam --face` crops around the largest detected face.
- **Automations** — meeting alerts, GitHub notification poll, systemd failure hooks, music
  detection → native mic sync scene, camera-driven auto-dim/wake, animated weather page.
- **Mouse-chasing Mochi** — `pixelpet chase 30` or the remote UI makes the cat run after the
  desktop mouse pointer for a bit.
- **Phone companion (PWA)** — installable remote UI with live preview, notification form +
  history, slot gallery with thumbnails/upload/clear, alarm/eco editors, automation toggles,
  pixel selfie button.
- **Agent hooks** — `pixelagent waiting|done|error|working "label"` sends agent notifications;
  wired into Claude Code Stop/Notification hooks.
- **Daily auto-art** — `pixelart-daily` builds a prompt from today's weather, next calendar
  event and latest public GitHub push, generates with qwen-image (procedural fallback) and
  stores it in gallery slot 11 via the laptop systemd timer at 08:30.

## How the pieces fit together

`pixelbridge` is the only process that talks BLE to the display. Everything else calls its
HTTP API: `pixelpet` and `pixelnoc` run as systemd user services and take turns on the screen,
`pixelcam` streams frames while active, and `pixelart` pushes generated art from the laptop
with `--hold N` so the pet/NOC stay out of the way for a while. Priority rules:

- Manual `pixelbridge` commands and `pixelart --hold` win; NOC yields ~15 s and the pet ~45 s
  (or for the hold duration).
- Active NOC keeps the pet away; `pixelnoc pause` brings the pet back in ~90 s.
- `pixelcam` counts as an external display user while streaming.

## Setup on the desktop

Each Python component has its own venv and systemd user unit:

```sh
cd ~/pixelbridge && python3 -m venv .venv && .venv/bin/pip install -e .
cp pixelbridge.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now pixelbridge pixelpet pixelnoc
```

The live folders on the desktop are `~/pixelbridge`, `~/pixelpet`, `~/pixelnoc`,
`~/pixelcam`; `/home/theeverjew/pixel-display` is a checkout of this repo for reference.
The `.service` files use absolute paths under `/home/theeverjew`.

Desktop extras installed alongside:
- `~/pixelnoc/.env` (0600): `PIXELNOC_GMAIL_USER`, `PIXELNOC_GMAIL_APP_PASSWORD`,
  `PIXELNOC_GITHUB_TOKEN` (loaded by `pixelnoc.service` via `EnvironmentFile=`).
- `~/.local/bin/pixelnotify` and `~/.local/bin/pixelagent` wrappers into the pixelbridge venv.
- `~/.config/systemd/user/pixelnotify@.service` plus `notify-failure.conf` drop-ins on
  `pixelbridge`, `pixelpet`, `pixelnoc`, `laptop-llm-tunnel`, `model-switch`, `atlas-web`,
  `claude-screen`, `opencode-worker`.
- Persistent state: `~/pixelbridge/.state/slots.json`, `~/pixelnoc/alerted.json`,
  `~/pixelnoc/github_seen.json`, `~/pixelnoc/email_seen.json`.
- `~/pixelcam/.venv` with OpenCV 4.x for `pixelcam --face`.
- `tailscale serve --bg --https=8445 http://127.0.0.1:8787` for the tailnet-only remote UI.

## Setup on the laptop

`pixelart` is a single Python script (needs Pillow) that calls `~/code/qwen-image-2.1/qwen-image`
and pushes to the desktop with `pp-cli` (or directly over HTTP when `PIXELART_BRIDGE_URL` /
`--bridge-url` is set):

```sh
ln -sf ~/pixel-display/pixelart/pixelart ~/.local/bin/pixelart
pixelart "an orange cat astronaut floating in space"
ln -sf ~/pixelart/pixelart-daily ~/.local/bin/pixelart-daily
cp pixelart/pixelart-daily.service pixelart/pixelart-daily.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now pixelart-daily.timer
```

`~/pixelart/pixelart-daily` runs at 08:30 daily and stores the result in display slot 11;
`~/.local/bin/pixelagent` (`waiting|done|error|working|notify`) is wired into Claude Code
`Stop` and `Notification` hooks.

See each subdirectory's README for usage, API endpoints and flags.
