# pixelcam

Live 32×32 pixel-cam mirror: the desktop's ESP32-S3 UVC camera (`/dev/video0`) → downscaled and
pixel-art processed → pushed frame-by-frame to the iDotMatrix display via `pixelbridge`.

Pure standard-library Python + `ffmpeg` (no venv needed).

## Usage (on the desktop)

```sh
~/pixelcam/pixelcam --once                       # snapshot: one frame -> display
~/pixelcam/pixelcam --seconds 20                 # stream 20s (defaults: color, 5 levels, gamma 1.8, auto target 60, no dither)
~/pixelcam/pixelcam --seconds 30 --mode gameboy --levels 4   # 4-shade DMG green look
~/pixelcam/pixelcam --seconds 30 --mode gray --levels 5
~/pixelcam/pixelcam --seconds 30 --mode amber --levels 2   # 1-bit amber terminal
~/pixelcam/pixelcam --seconds 0                  # stream until Ctrl-C
~/pixelcam/pixelcam --seconds 10 --preview-dir ~/Pictures/pixelcam --no-push  # test only, no display
~/pixelcam/pixelcam --seconds 30 --face --face-margin 1.6   # crop around the largest face
```

`--face` uses OpenCV Haar detection on a 320×240 capture and crops a smoothed square around
the largest face before the normal 32×32 palette processing. If system Python lacks `cv2`,
`pixelcam` re-execs itself with `~/pixelcam/.venv/bin/python` when it exists
(`pip install opencv-python-headless numpy`). Faces missing for >0.5 s fall back to a
centred square crop.

From the laptop:
```sh
pp-cli run --peer pp-desktop-ts -- '~/pixelcam/pixelcam --seconds 20'
```

## Options

| Option | Meaning |
|---|---|
| `--once` / `--seconds N` / `--frames N` | snapshot, duration, or exact frame count (`--seconds 0` = until Ctrl-C) |
| `--mode color\|gray\|gameboy\|mono\|amber` | palette style (color = RGB quantized with Bayer dithering) |
| `--levels N` | quantization levels: 5 → 125 colors (default), 4 → 64 colors, 3 → 27 colors; 4 for gameboy; 2–8 for gray |
| `--gamma 1.8` | gamma > 1 brightens the dark UVC camera |
| `--no-auto` / `--gain G` / `--target 60` | auto-exposure gain toward a target mean luma (on by default), or fixed gain |
| `--dither` / `--no-dither` / `--dither-strength 0.6` | 4×4 Bayer ordered dithering (off by default) |
| `--device /dev/video0` | V4L2 capture device |
| `--bridge-url URL` | pixelbridge daemon (default `http://127.0.0.1:8787`) |
| `--brightness N` | optionally set display brightness first |
| `--preview-dir DIR` | writes `last.png` (32×32) and `last_big.png` (256×256 nearest) |
| `--no-push` | process only (preview/test) |

## How it works

1. `ffmpeg -f v4l2 -i /dev/video0 -vf scale=32:32:flags=area -pix_fmt rgb24 -f rawvideo -`
   streams 3072-byte frames.
2. `Processor` applies auto-exposure gain + gamma LUT, then Bayer-dithered quantization
   into the chosen palette. Pure Python (~few ms/frame).
3. Each frame is POSTed as base64 raw RGB to `pixelbridge /frame` with `source: pixelcam`.
   The daemon encodes a 32×32 PNG and uploads it to the display over BLE
   (≈80 ms/frame ack for a live 32×32 frame; measured ≈5 fps end-to-end in the dim room, camera-limited).
4. While streaming, PixelCam counts as an external display user: the Desk NOC and Pixel Pet
   yield. After it stops, the NOC returns in ~15 s and the Pet later. The last frame stays
   on the display until then.

## Notes

- The ESP32-S3 UVC camera is the same device that views the room and the pixel board itself,
  so the display shows a hall-of-mirrors effect when the camera sees the board.
- The display takes a few seconds to first show an image after NOC/GIF content; streaming
  frames apply quickly thereafter.
- `last.png` / `last_big.png` in `~/Pictures/pixelcam/` always hold the last processed frame.
