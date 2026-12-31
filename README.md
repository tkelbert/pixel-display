# pixel-display

Everything for the 32×32 iDotMatrix BLE LED pixel display (IDM `32*32XSP` board, `IDM-DBD7B8`):
the bridge daemon that owns the Bluetooth connection, the things that live on the screen,
and the laptop-side pixel art generator.

```
pixelbridge/   daemon + CLI + MCP server for the display (HTTP on 127.0.0.1:8787)
pixelpet/      Mochi — ambient pixel cat that lives on the display (HTTP 8791)
pixelnoc/      Desk NOC — clock / system / weather / host dashboard pages (HTTP 8792)
pixelcam/      live 32×32 mirror from the desktop's ESP32-S3 UVC camera
pixelart/      laptop-side CLI: qwen-image → 32×32 pixel art → push over pp-cli
examples/      sample generated art (orange cat astronaut)
```

## How the pieces fit together

`pixelbridge` is the only process that talks BLE to the display. Everything else calls its
HTTP API: `pixelpet` and `pixelnoc` run as systemd user services and take turns on the screen,
`pixelcam` streams frames while active, and `pixelart` pushes generated art from the laptop
with `--hold N` so the pet/NOC stay out of the way for a while. Priority rules:

- Manual `pixelbridge` commands and `pixelart --hold` win; NOC yields ~15 s and the pet ~45 s
  (or for the hold duration).
- Active NOC keeps the pet away; `pixelnoc pause` brings the pet back in ~25 s.
- `pixelcam` counts as an external display user while streaming.

## Setup on the desktop

Each Python component has its own venv and systemd user unit:

```sh
cd ~/pixelbridge && python3 -m venv .venv && .venv/bin/pip install -e .
cp pixelbridge.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now pixelbridge pixelpet pixelnoc
```

Clone this repo so the folders live at `~/pixelbridge`, `~/pixelpet`, `~/pixelnoc`,
`~/pixelcam`. The `.service` files use absolute paths under `/home/theeverjew`.

## Setup on the laptop

`pixelart` is a single Python script (needs Pillow) that calls `~/code/qwen-image-2.1/qwen-image`
and pushes to the desktop with `pp-cli`:

```sh
ln -sf ~/pixel-display/pixelart/pixelart ~/.local/bin/pixelart
pixelart "an orange cat astronaut floating in space"
```

See each subdirectory's README for usage, API endpoints and flags.
