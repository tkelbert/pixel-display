# pixelbridge

Local daemon + CLI + MCP server for iDotMatrix-compatible 32×32 BLE LED pixel displays
(tested with a Temu/IDM `32*32XSP` board advertising as `IDM-DBD7B8`).

The Python library `idotmatrix-api-client` handles the reverse-engineered BLE protocol.
`pixelbridge` owns the single BLE connection and exposes it over a local HTTP JSON API
so any tool, script, agent or MCP client can draw on the display.

## Layout

- `pixelbridge/daemon.py` — BLE connection manager + Starlette HTTP API (`127.0.0.1:8787`)
- `pixelbridge/cli.py` — `pixelbridge` CLI (talks HTTP to the daemon)
- `pixelbridge/mcp_server.py` — `pixelbridge-mcp` MCP stdio server (mcp 2.x `MCPServer`)
- `.venv/` — virtualenv with `idotmatrix-api-client`, `mcp`, `starlette`, `uvicorn`

## Run

```sh
# daemon (what the systemd user unit runs)
~/pixelbridge/.venv/bin/pixelbridge serve

# or via systemd --user
systemctl --user status pixelbridge
systemctl --user restart pixelbridge
```

Environment variables: `PIXELBRIDGE_MAC` (default `90:40:0A:DB:D7:B8`),
`PIXELBRIDGE_URL` (default `http://127.0.0.1:8787`), `PIXELBRIDGE_PORT` (default `8787`).
`PIXELBRIDGE_AUTO_RESET` (default on) sends the device's BLE firmware reset command
automatically when a media upload is rejected, then retries the upload; it is
rate-limited to once per `PIXELBRIDGE_AUTO_RESET_COOLDOWN` seconds (default 60).

## CLI examples

```sh
PB=~/pixelbridge/.venv/bin/pixelbridge

$PB status
$PB text "hello from pixelbridge" --mode marquee --speed 60 --color '#00ff88'
$PB color '#102030'
$PB brightness 40
$PB image ~/Pictures/pixelart.png          # PNG/JPG shown immediately (32x32 resized)
$PB image ~/Pictures/anim.gif              # GIF upload
$PB image ~/Pictures/pixelart.png --slot 3 --display-time 10   # persistent carousel slot
$PB frame /path/to/raw.rgb                 # exact 3072-byte 32x32 RGB frame
$PB clock --style 3
$PB countdown 5 0
$PB score 3 2
$PB effect 0 --colors '#ff0000' '#00ff00' '#0000ff'
$PB off / $PB on
```

## HTTP API (JSON, `http://127.0.0.1:8787`)

| Method & path | Body |
|---|---|
| `GET /status` | — |
| `POST /text` | `{"text":"hi","mode":"marquee","speed":95,"font_size":16,"color":"#RRGGBB","bg_color":"#000000","color_mode":"white"}` |
| `POST /color` | `{"color":"#RRGGBB"}` |
| `POST /clear` | `{}` |
| `POST /brightness` | `{"value":0..100}` |
| `POST /power` | `{"on":true}` |
| `POST /flip` | `{"flip":true}` |
| `POST /clock` | `{"style":0..7,"show_date":true,"hour24":true,"color":"#RRGGBB"}` |
| `POST /time` | `{}` or `{"iso":"2026-12-30T16:00:00"}` |
| `POST /countdown` | `{"action":"start\|stop\|pause\|resume\|restart","minutes":5,"seconds":0}` |
| `POST /chronograph` | `{"action":"start\|pause\|resume\|reset"}` |
| `POST /score` | `{"a":0,"b":0}` |
| `POST /effect` | `{"style":0..6,"colors":["#ff0000","#00ff00"]}` |
| `POST /image` | `{"path":"/path/on/desktop.png"}` or `{"data":"<base64>"}` + optional `slot` (0–11), `display_time`, `resize_mode` (`fit\|fill\|stretch`), `palletize`, `colors`, `background_color` |
| `POST /raw` or `/frame` | `{"data":"<base64 of 3072 raw RGB bytes>"}` or `{"path":"..."}` |

Errors: HTTP 4xx/5xx with `{"ok": false, "error": "..."}`. Success: `{"ok": true, ...}`.

## MCP server

`~/pixelbridge/.venv/bin/pixelbridge-mcp` (same as `pixelbridge mcp`) runs an MCP stdio
server exposing tools: `pixelbridge_status`, `display_text`, `show_color`, `clear_display`,
`set_brightness`, `set_power`, `rotate_display`, `show_clock`, `start_countdown`,
`show_score`, `show_effect`, `show_image`, `show_raw_frame`, `list_screensavers`,
`start_screensaver`, `stop_screensaver`.

OpenCode / Claude MCP config example:

```json
{
  "mcp": {
    "pixelbridge": {
      "type": "local",
      "command": ["/home/theeverjew/pixelbridge/.venv/bin/pixelbridge-mcp"],
      "enabled": true
    }
  }
}
```

Note: only one BLE central can talk to the display at a time — close the official
iDotMatrix phone app (or disconnect the phone's Bluetooth) while the daemon is connected.

## Smoke test

```sh
~/pixelbridge/.venv/bin/python ~/pixelbridge/smoke_test.py
```

## Notifications, remote UI and extra modes

```sh
PB=~/pixelbridge/.venv/bin/pixelbridge
~/.local/bin/pixelnotify "build finished" --icon check --priority 8 --duration 8
$PB notify "backup done" --icon check
$PB alarm --hour 7 --minute 30 --weekdays mon-fri      # native alarm (slot 0)
$PB alarm --hour 7 --minute 30 --disable
$PB eco --start 23:00 --end 07:00 --brightness 10      # native night dimming
$PB music scene --type 2 --sensitivity 60              # native mic music sync
$PB music stop
$PB graffiti 10,10,#ff0000 11,10,#00ff00 --clear
$PB slots
$PB slots --clear 0 1 2
$PB snake new
$PB snake step --dir right
$PB snake state
$PB snake stop
$PB screensaver starfield                      # generative pixel-art animation
$PB screensaver cycle --fps 6                  # rotate through all modes
$PB screensaver stop / $PB screensaver list
```

Screensaver modes: `starfield`, `matrix`, `fire`, `plasma`, `aurora`, `dvd` (bouncing
PIX logo), `fireworks`, `ripples`, plus `random` and `cycle`. The daemon renders a
4-second looping 32×32 GIF server-side and uploads it once — the display then plays it
natively at the requested `fps` (1–15, default 8) with no ongoing BLE traffic. `cycle`
uploads a fresh mode every `cycle_seconds` (default 20). The remote UI includes a
screensaver picker/start/stop section. A running screensaver holds the display away from
NOC/pet and stops automatically when another manual command or notification arrives;
if an upload fails, it stops cleanly and reports the error instead of reconnect-looping.

Remote UI (`/remote`) is a PWA served with `/manifest.webmanifest`, `/sw.js` and
`/static/icons/*`: it includes live preview, notification form + history, AI subscription
usage cards (Claude Code / Antigravity / OpenAI Codex / DeepSeek from pixelnoc), slot gallery
(thumbnails, upload + scale-to-32×32 in the browser, clear), alarm/eco editors,
auto-brightness/music toggles, selfie button and snake D-pad. Slot metadata and thumbnails
persist in `~/pixelbridge/.state/slots.json`. `POST /remote/selfie` runs
`~/pixelcam/pixelcam --once --face --no-push`, saves a copy in `~/Pictures/pixelcam/` and
pushes it with a hold. `contrib/pixelagent` is the CLI agents/hooks use to send
`waiting`/`done`/`error`/`notify` messages (tries localhost, then the tailscale URL).

HTTP additions: `POST /notify` (`text`, `duration`, `priority` 1-10, `color`, `icon`),
`POST /notify/clear`, `POST /hold` (`{"seconds":N}` or `{"clear":true}` — hold the display
away from pet/NOC without drawing), `POST /alarm`, `POST /eco`, `POST /music`, `POST /graffiti`,
`GET /slots`, `POST /slots/clear`, `GET/POST /game/snake*`, `GET /screensaver`,
`POST /screensaver/start` (`mode`, `fps`, optional `cycle_seconds`, `seed`),
`POST /screensaver/stop`, `GET /preview.png`, `GET /remote` (phone remote page),
`GET /remote/status`, `POST /remote/pet`, `POST /remote/noc`. `GET /` redirects to `/remote`.

The notification hub runs inside the daemon: it shows an optional icon (bell, mail, check,
alert, heart, chat, info) for ~1.5 s then a scrolling message, holds Pixel Pet / Desk NOC
for the duration, and lets priority 10 alerts preempt lower-priority messages.

## systemd failure alerts

`contrib/pixelnotify@.service` is a oneshot template that sends a priority-10 alert
notification when a user unit fails. Install it as
`~/.config/systemd/user/pixelnotify@.service`, then add a drop-in for any unit you want
watched:

```ini
# ~/.config/systemd/user/pixelnoc.service.d/notify-failure.conf
[Unit]
OnFailure=pixelnotify@%n.service
```

Then `systemctl --user daemon-reload`. A failing `pixelnoc.service` fires
`pixelnotify@pixelnoc.service.service` which runs
`pixelnotify "pixelnoc.service failed" --icon alert --priority 10`.

## Hold (pause the pixelpet)

Any drawing command accepts `--hold N` (or JSON `"hold_seconds": N`) to keep the pixelpet
from restoring itself for N seconds — e.g. pin a generated artwork for 5 minutes:

```sh
pixelbridge image artwork.png --hold 300
```
