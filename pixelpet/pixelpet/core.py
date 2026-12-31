"""Pixel Pet core: state machine, activity sensing, and display sync to pixelbridge."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import logging
import math
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import chase, sprites

log = logging.getLogger("pixelpet")

HOME = Path.home()
PET_DIR = Path(os.environ.get("PIXELPET_DIR", HOME / "pixelpet"))
STATE_FILE = PET_DIR / "state.json"
BRIDGE_URL = os.environ.get("PIXELBRIDGE_URL", "http://127.0.0.1:8787").rstrip("/")
CONTROL_HOST = os.environ.get("PIXELPET_HOST", "127.0.0.1")
CONTROL_PORT = int(os.environ.get("PIXELPET_PORT", "8791"))

IDLE_SLEEP_SECONDS = float(os.environ.get("PIXELPET_IDLE_SLEEP", "900"))
EXTERNAL_HOLD_SECONDS = float(os.environ.get("PIXELPET_EXTERNAL_HOLD", "45"))
NOC_HOLD_SECONDS = float(os.environ.get("PIXELPET_NOC_HOLD", "90"))
TICK_SECONDS = 1.0

XP_THRESHOLDS = [0, 25, 70, 140, 250, 420, 650, 1000, 1500, 2200]


class Activity:
    """Cheap desktop activity sensing: CPU busy, GPU busy (nvidia-smi), mouse movement (xdotool)."""

    def __init__(self) -> None:
        self.prev_idle, self.prev_total = self._cpu_times()
        self.last_mouse: Any = None
        self.last_activity = time.time()
        self.busy_until = 0.0
        self.last_gpu = 0
        self.last_cpu = 0.0
        self.display_env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
        self.xdotool_ok = self._probe_xdotool()
        self._screen: tuple[int, int] | None = None

    def screen_size(self) -> tuple[int, int]:
        if self._screen:
            return self._screen
        try:
            out = subprocess.run(["xdotool", "getdisplaygeometry"], env=self.display_env,
                                 capture_output=True, text=True, timeout=2).stdout.split()
            if len(out) >= 2:
                self._screen = (max(1, int(out[0])), max(1, int(out[1])))
        except Exception:
            pass
        return self._screen or (1920, 1080)

    @staticmethod
    def _cpu_times() -> tuple[int, int]:
        try:
            with open("/proc/stat", "r", encoding="utf-8") as fh:
                parts = [int(x) for x in fh.readline().split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            return idle, sum(parts)
        except Exception:
            return 0, 0

    @staticmethod
    def _gpu_util() -> int:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2,
            ).stdout
            vals = [int(x.strip()) for x in out.splitlines() if x.strip().isdigit()]
            return max(vals) if vals else 0
        except Exception:
            return 0

    def _probe_xdotool(self) -> bool:
        try:
            r = subprocess.run(["xdotool", "getmouselocation", "--shell"], env=self.display_env,
                               capture_output=True, text=True, timeout=2)
            return r.returncode == 0 and "X=" in r.stdout
        except Exception:
            return False

    def _mouse_pos(self) -> Any:
        if not self.xdotool_ok:
            return None
        try:
            out = subprocess.run(["xdotool", "getmouselocation", "--shell"], env=self.display_env,
                                 capture_output=True, text=True, timeout=2).stdout
            vals = {}
            for line in out.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    vals[k] = v
            if "X" in vals and "Y" in vals:
                return (vals["X"], vals["Y"])
        except Exception:
            self.xdotool_ok = False
        return None

    def poll(self) -> tuple[bool, float]:
        """Returns (busy, last_activity_ts). Blocking, run in a thread."""
        now = time.time()
        idle, total = self._cpu_times()
        d_idle = idle - self.prev_idle
        d_total = total - self.prev_total
        self.prev_idle, self.prev_total = idle, total
        cpu_busy = 0.0 if d_total <= 0 else max(0.0, 1.0 - d_idle / d_total)
        self.last_cpu = cpu_busy
        gpu = self._gpu_util()
        self.last_gpu = gpu
        if cpu_busy > 0.55 or gpu >= 15:
            self.busy_until = now + 15.0
        mouse = self._mouse_pos()
        if mouse is not None and mouse != self.last_mouse:
            self.last_mouse = mouse
            self.last_activity = now
        return now < self.busy_until, self.last_activity


class Pet:
    def __init__(self) -> None:
        now = time.time()
        self.state: dict[str, Any] = {
            "name": "Mochi",
            "born": now,
            "energy": 82.0,
            "happiness": 75.0,
            "xp": 0,
            "sleeping": False,
            "last_interaction": now,
            "last_tick": now,
            "event": None,
            "total_fed": 0,
            "total_pets": 0,
            "total_plays": 0,
        }
        self._dirty = False

    # -- persistence -----------------------------------------------------
    def load(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text())
            if isinstance(data, dict):
                self.state.update({k: v for k, v in data.items() if k in self.state or k in ("total_fed", "total_pets", "total_plays")})
        except FileNotFoundError:
            pass
        except Exception as exc:
            log.warning("could not read %s: %s", STATE_FILE, exc)
        # normalize numbers
        for key in ("energy", "happiness"):
            try:
                self.state[key] = max(0.0, min(100.0, float(self.state.get(key, 60.0))))
            except Exception:
                self.state[key] = 60.0
        for key in ("xp", "total_fed", "total_pets", "total_plays"):
            try:
                self.state[key] = int(self.state.get(key, 0))
            except Exception:
                self.state[key] = 0
        self.state["sleeping"] = bool(self.state.get("sleeping", False))
        self.state["last_tick"] = time.time()

    def save(self) -> None:
        PET_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        os.replace(tmp, STATE_FILE)
        self._dirty = False

    # -- derived ---------------------------------------------------------
    @property
    def level(self) -> int:
        lvl = 1
        for i, t in enumerate(XP_THRESHOLDS):
            if self.state["xp"] >= t:
                lvl = i + 1
        return lvl

    def xp_next(self) -> int | None:
        lvl = self.level
        return XP_THRESHOLDS[lvl] if lvl < len(XP_THRESHOLDS) else None

    # -- time ------------------------------------------------------------
    def tick(self, now: float, busy: bool, last_activity: float) -> None:
        elapsed = now - float(self.state.get("last_tick", now))
        elapsed = max(0.0, min(elapsed, 3600.0))
        self.state["last_tick"] = now
        if elapsed > 0:
            self.state["energy"] = max(0.0, self.state["energy"] - elapsed * (100.0 / (10 * 3600)))
            self.state["happiness"] = max(0.0, self.state["happiness"] - elapsed * (100.0 / (16 * 3600)))
            self._dirty = True
        ev = self.state.get("event")
        if isinstance(ev, dict) and ev.get("until", 0) <= now:
            self.state["event"] = None
            self._dirty = True

    def desired_state(self, now: float, busy: bool, last_activity: float) -> str:
        ev = self.state.get("event")
        if isinstance(ev, dict) and ev.get("until", 0) > now and ev.get("name") in sprites.STATE_FRAMES:
            return str(ev["name"])
        if self.state["sleeping"]:
            return "sleep"
        if busy:
            return "work"
        if self.state["energy"] <= 15:
            self.state["sleeping"] = True
            self._dirty = True
            return "sleep"
        last_touch = max(float(self.state.get("last_interaction", 0)), last_activity)
        idle_since = now - last_touch
        hour = dt.datetime.now().hour
        night = hour < 7 or hour >= 23
        if idle_since > IDLE_SLEEP_SECONDS or (night and idle_since > 1800):
            self.state["sleeping"] = True
            self._dirty = True
            return "sleep"
        return "idle"

    # -- actions ---------------------------------------------------------
    def _set_event(self, name: str, seconds: float, now: float) -> None:
        self.state["event"] = {"name": name, "until": now + seconds}
        self._dirty = True

    def action_pet(self, now: float) -> dict[str, Any]:
        self.state["happiness"] = min(100.0, self.state["happiness"] + 12)
        self.state["xp"] += 3
        self.state["total_pets"] += 1
        self.state["sleeping"] = False
        self.state["last_interaction"] = now
        self._set_event("happy", 8, now)
        return self.snapshot(now)

    def action_feed(self, now: float) -> dict[str, Any]:
        self.state["energy"] = min(100.0, self.state["energy"] + 35)
        self.state["happiness"] = min(100.0, self.state["happiness"] + 8)
        self.state["xp"] += 5
        self.state["total_fed"] += 1
        self.state["sleeping"] = False
        self.state["last_interaction"] = now
        self._set_event("eat", 6, now)
        return self.snapshot(now)

    def action_play(self, now: float) -> dict[str, Any]:
        self.state["energy"] = max(5.0, self.state["energy"] - 8)
        self.state["happiness"] = min(100.0, self.state["happiness"] + 20)
        self.state["xp"] += 8
        self.state["total_plays"] += 1
        self.state["sleeping"] = False
        self.state["last_interaction"] = now
        self._set_event("happy", 10, now)
        return self.snapshot(now)

    def action_sleep(self, now: float) -> dict[str, Any]:
        self.state["sleeping"] = True
        self.state["event"] = None
        self._dirty = True
        return self.snapshot(now)

    def action_wake(self, now: float) -> dict[str, Any]:
        self.state["sleeping"] = False
        self.state["last_interaction"] = now
        self._dirty = True
        return self.snapshot(now)

    def snapshot(self, now: float) -> dict[str, Any]:
        return {
            "name": self.state["name"],
            "energy": round(self.state["energy"], 1),
            "happiness": round(self.state["happiness"], 1),
            "xp": self.state["xp"],
            "level": self.level,
            "xp_next": self.xp_next(),
            "sleeping": self.state["sleeping"],
            "event": self.state.get("event"),
            "last_interaction_age_s": round(max(0.0, now - float(self.state.get("last_interaction", now))), 1),
            "total_fed": self.state["total_fed"],
            "total_pets": self.state["total_pets"],
            "total_plays": self.state["total_plays"],
        }


class PetDaemon:
    def __init__(self) -> None:
        self.pet = Pet()
        self.activity = Activity()
        self.displayed_state: str | None = None
        self.last_push_ts = 0.0
        self.busy = False
        self.last_activity = time.time()
        self.last_desired = "idle"
        self._last_save = time.time()
        self._stop = False
        self.chase_active = False
        self.chase_until = 0.0
        self.chase_catches = 0
        self.chase_frames = 0
        self.chase_started = 0.0
        self.chase_caught = False
        self.chase_pos: list[float] = [16.0, 20.0]
        self.chase_target: list[int] = [16, 8]
        self.chase_last_error: str | None = None

    # -- pixelbridge HTTP (blocking; run in thread) ----------------------
    @staticmethod
    def _bridge_get(path: str, timeout: float = 3.0) -> dict[str, Any]:
        req = urllib.request.Request(BRIDGE_URL + path, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    @staticmethod
    def _bridge_post(path: str, payload: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        req = urllib.request.Request(
            BRIDGE_URL + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    def _get_meta(self) -> dict[str, Any] | None:
        try:
            return self._bridge_get("/meta", timeout=2.0)
        except Exception:
            return None

    def _push_state(self, state: str) -> bool:
        gif = sprites.render_gif(state)
        payload = {
            "data": base64.b64encode(gif).decode(),
            "filename": f"pet_{state}.gif",
            "source": "pixelpet",
        }
        try:
            result = self._bridge_post("/image", payload, timeout=60.0)
            return bool(result.get("ok"))
        except Exception as exc:
            log.warning("push of %s failed: %s", state, exc)
            return False

    # -- main loop -------------------------------------------------------
    async def step(self) -> dict[str, Any]:
        now = time.time()
        busy, last_activity = await asyncio.to_thread(self.activity.poll)
        self.busy = busy
        self.last_activity = last_activity
        self.pet.tick(now, busy, last_activity)
        desired = self.pet.desired_state(now, busy, last_activity)
        self.last_desired = desired

        meta = await asyncio.to_thread(self._get_meta)
        last_external = float(meta.get("last_external_ts", 0.0)) if meta else 0.0
        hold_until = float(meta.get("external_hold_until", 0.0)) if meta else 0.0
        last_noc = float(meta.get("last_noc_ts", 0.0)) if meta else 0.0
        lock_until = max(last_external + EXTERNAL_HOLD_SECONDS, hold_until,
                         last_noc + NOC_HOLD_SECONDS if last_noc else 0.0)
        lock_clear = meta is not None and now >= lock_until
        pet_on_screen = self.last_push_ts > 0 and self.last_push_ts >= max(last_external, last_noc)

        pushed = False
        if lock_clear and (not pet_on_screen or desired != self.displayed_state):
            ok = await asyncio.to_thread(self._push_state, desired)
            if ok:
                self.displayed_state = desired
                self.last_push_ts = time.time()
                self.pet._dirty = True
                pushed = True
                log.info("display -> %s (%.0f bytes gif)", desired, len(sprites.render_gif(desired)))

        if self.pet._dirty and (now - self._last_save > 15 or pushed):
            self.pet.save()
            self._last_save = now
        return {
            "desired_state": desired,
            "displayed_state": self.displayed_state,
            "pushed": pushed,
            "pet_on_screen": pet_on_screen,
            "external_lock": not lock_clear,
            "last_external_age_s": round(now - last_external, 1) if last_external else None,
            "busy": busy,
            "cpu": round(self.activity.last_cpu, 2),
            "gpu": self.activity.last_gpu,
            "control": self.pet.snapshot(now),
        }

    # -- mouse-chasing mode ------------------------------------------------
    def _chase_status(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        return {
            "active": self.chase_active,
            "remaining_s": round(max(0.0, self.chase_until - now), 1) if self.chase_active else 0.0,
            "catches": self.chase_catches,
            "frames": self.chase_frames,
            "pos": [round(self.chase_pos[0], 1), round(self.chase_pos[1], 1)],
            "target": [int(self.chase_target[0]), int(self.chase_target[1])],
            "error": self.chase_last_error,
        }

    def start_chase(self, seconds: float = 30.0) -> dict[str, Any]:
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            raise ValueError("seconds must be a number") from None
        seconds = max(5.0, min(300.0, seconds))
        now = time.time()
        if not self.chase_active:
            self.chase_pos = [16.0, 20.0]
            self.chase_target = [16, 8]
            self.chase_catches = 0
            self.chase_frames = 0
            self.chase_caught = False
            self.chase_last_error = None
            self.chase_started = now
        self.chase_active = True
        self.chase_until = now + seconds
        return {"chase": self._chase_status(now)}

    def stop_chase(self) -> dict[str, Any]:
        self.chase_until = 0.0
        self.chase_active = False
        return {"chase": self._chase_status(time.time())}

    def _read_mouse_target(self) -> list[int] | None:
        pos = self.activity._mouse_pos()
        if not pos:
            return None
        try:
            mx, my = float(pos[0]), float(pos[1])
        except (TypeError, ValueError):
            return None
        sx, sy = self.activity.screen_size()
        tx = int(round(mx / max(1, sx) * (chase.W - 1)))
        ty = int(round(my / max(1, sy) * (chase.H - 1)))
        return [max(2, min(chase.W - 3, tx)), max(2, min(chase.H - 3, ty))]

    def _push_chase_frame(self, raw: bytes, hold: float = 2.0) -> bool:
        payload = {"data": base64.b64encode(raw).decode(), "source": "chase",
                   "hold_seconds": hold, "png": True}
        try:
            res = self._bridge_post("/frame", payload, timeout=8.0)
            return bool(res.get("ok"))
        except Exception as exc:
            self.chase_last_error = f"{type(exc).__name__}: {exc}"
            return False

    async def _chase_loop(self) -> None:
        while not self._stop:
            try:
                now = time.time()
                if self.chase_active and now < self.chase_until:
                    target = await asyncio.to_thread(self._read_mouse_target)
                    if target:
                        self.chase_target = target
                    cx, cy = self.chase_pos
                    tx, ty = self.chase_target
                    dx, dy = tx - cx, ty - cy
                    dist = math.hypot(dx, dy)
                    if dist > 0.5:
                        step = min(dist, 1.7)
                        cx += dx / dist * step
                        cy += dy / dist * step
                    self.chase_pos = [cx, cy]
                    near = dist <= 2.4
                    if near and not self.chase_caught:
                        self.chase_catches += 1
                    self.chase_caught = near
                    im = chase.render_frame(cx, cy, tx, ty, tick=self.chase_frames, caught=near)
                    raw = im.tobytes()
                    meta = await asyncio.to_thread(self._get_meta)
                    if meta and meta.get("connected"):
                        await asyncio.to_thread(self._push_chase_frame, raw)
                    self.chase_frames += 1
                    await asyncio.sleep(0.18)
                    continue
                elif self.chase_active:
                    self.chase_active = False
                    log.info("chase ended (catches %d, frames %d)", self.chase_catches, self.chase_frames)
                await asyncio.sleep(0.1)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.chase_last_error = f"{type(exc).__name__}: {exc}"
                await asyncio.sleep(0.2)

    async def run(self) -> None:
        self.pet.load()
        PET_DIR.mkdir(parents=True, exist_ok=True)
        log.info("pixelpet starting (bridge=%s, state=%s)", BRIDGE_URL, STATE_FILE)
        chase_task = asyncio.create_task(self._chase_loop())
        try:
            while not self._stop:
                try:
                    await self.step()
                except Exception:
                    log.exception("pixelpet step failed")
                await asyncio.sleep(TICK_SECONDS)
        finally:
            chase_task.cancel()

    def status(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        return {
            "desired_state": self.last_desired,
            "displayed_state": self.displayed_state,
            "bridge_state": BRIDGE_URL,
            "busy": self.busy,
            "cpu": round(self.activity.last_cpu, 2),
            "gpu": self.activity.last_gpu,
            "last_push_age_s": round(now - self.last_push_ts, 1) if self.last_push_ts else None,
            "pet": self.pet.snapshot(now),
            "chase": self._chase_status(now),
        }
