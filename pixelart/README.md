# pixelart

Generate **32×32 pixel art** with the local `qwen-image` model (Qwen-Image-2.1 on the laptop iGPU),
pixelize it, and push it straight to the 32×32 iDotMatrix display on the desktop via `pixelbridge`.

## Usage

```sh
pixelart "an orange cat astronaut floating in space"
pixelart "neon cyberpunk city skyline at night" --palette 16 --seed 42
pixelart --from-image ~/Pictures/photo.jpg            # pixelize an existing image (no AI)
pixelart "a fox in a forest" --slot 3                  # also store in persistent carousel slot 3
pixelart "a red dragon" --hold 900                     # keep it on screen 15 min (pet stays away)
pixelart "a cute robot" --no-push                      # generate only, print gallery paths
```

## What it does

1. Runs `~/code/qwen-image-2.1/qwen-image` at 512×512 with a pixel-art prompt suffix
   (use `--raw-prompt` to skip the suffix; `--model omni` for the uncensored Omni variant).
2. Center-crops to square → LANCZOS resize to 32×32 → saturation/contrast boost →
   median-cut palette quantization (`--palette 24` default, `--dither` optional).
3. Saves to `~/Pictures/pixelart/`:
   - `art_<ts>_<name>.png` — 32×32 final art
   - `preview_<ts>_<name>.png` — 512×512 nearest-neighbour preview
   - `art_<ts>_<name>.json` — prompt/seed/palette metadata
4. Pushes the PNG to the desktop's pixelbridge daemon over Personal Protocol (`pp-cli`).
   Default `--hold 300` keeps the Pixel Pet paused for 5 minutes; after that the pet returns.
   If `pp-cli` asks for FIDO2/fingerprint, touch the sensor.

Flags: `--seed`, `--size`, `--palette`, `--dither / --no-dither`, `--saturate`, `--contrast`,
`--slot 0-11`, `--hold N`, `--brightness N`, `--name`, `--out-dir`, `--keep-source`.

Set `PIXELART_BRIDGE_URL` (or `--bridge-url`) to push over pixelbridge HTTP instead of
`pp-cli` (e.g. `https://tom-ms-7d75.tail52a141.ts.net:8445`); slot uploads skip the hold.

## Daily auto-art

`pixelart-daily` builds a prompt from the desktop NOC's live weather, next calendar event
(if within 2 days) and the latest public GitHub push, generates it with qwen-image, and
stores the 32×32 result in gallery slot 11 (`PIXELART_DAILY_SLOT`). If qwen-image fails,
it falls back to a deterministic procedural pixel-art scene. A state file in
`~/.local/state/pixelart-daily/last` avoids running twice a day (`--force` overrides,
`--dry-run` prints the prompt). `pixelart-daily.service` + `.timer` run it at 08:30 with
`Persistent=true`; install both into `~/.config/systemd/user/` and enable the timer.
