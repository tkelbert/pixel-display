# pixelpet

**Mochi** — an ambient orange pixel cat that lives on the 32×32 iDotMatrix display.
It talks to the `pixelbridge` daemon over HTTP and renders animated GIFs for each state.

## States

| State | Trigger |
|---|---|
| `idle` | default — blinking, tail sway, occasional smile |
| `sleep` | `pixelpet sleep`, night hours (23:00–07:00), 15 min of desktop idle, or energy ≤ 15 |
| `happy` | `pixelpet pet` / `pixelpet play` (hearts + bouncing) |
| `eat` | `pixelpet feed` (food bowl) |
| `work` | desktop GPU ≥ 15% or CPU ≥ 55% (cat focused on a laptop) |

## Commands

```sh
PP=~/pixelpet/.venv/bin/pixelpet

$PP status            # pretty summary
$PP status --json     # full JSON
$PP pet               # scratches / happy 8s, +happiness, +xp
$PP feed              # eat 6s, +energy, +happiness, +xp
$PP play              # happy 10s, +happiness, −energy, +xp
$PP sleep / $PP wake
$PP event happy --duration 8
$PP preview /tmp/mochi.png
```

While the daemon is running it exposes the same controls on `http://127.0.0.1:8791`
(`GET /status`, `POST /pet`, `/feed`, `/play`, `/sleep`, `/wake`, `/event`).

## Behaviour notes

- **Yields to other display users:** pixelbridge tracks the last non-pet command; the pet
  won't overwrite the display for 45s (`PIXELPET_EXTERNAL_HOLD`) after any manual
  `pixelbridge text/color/image/clock` command, then restores itself.
- **Activity sensing:** CPU (`/proc/stat`), NVIDIA GPU util (`nvidia-smi`), and mouse
  movement via `xdotool` on `DISPLAY=:0`.
- **State** persists to `~/pixelpet/state.json` (energy/happiness slowly decay;
  XP thresholds level the pet up: 25, 70, 140, 250, …).
- Runs as systemd user service `pixelpet.service` (started after `pixelbridge.service`).

## Files

- `pixelpet/sprites.py` — PIL-drawn 16×16 cat ×2 = 32×32, 5 animated states → looped GIFs (~1 KB each).
- `pixelpet/core.py` — `Activity`, `Pet` state machine, `PetDaemon` loop (1s tick + push on state change).
- `pixelpet/server.py` — Starlette control API + runner.
- `pixelpet/cli.py` — `pixelpet` CLI.
