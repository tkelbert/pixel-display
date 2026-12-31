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
`show_score`, `show_effect`, `show_image`, `show_raw_frame`.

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

## Hold (pause the pixelpet)

Any drawing command accepts `--hold N` (or JSON `"hold_seconds": N`) to keep the pixelpet
from restoring itself for N seconds — e.g. pin a generated artwork for 5 minutes:

```sh
pixelbridge image artwork.png --hold 300
```
