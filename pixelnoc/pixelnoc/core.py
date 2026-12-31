"""Desk NOC daemon: renders rotating dashboard pages and pushes them to pixelbridge."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import logging
import os
import time
import urllib.request
from typing import Any

from . import render
from .collect import Collector

log = logging.getLogger("pixelnoc")

BRIDGE_URL = os.environ.get("PIXELBRIDGE_URL", "http://127.0.0.1:8787").rstrip("/")
CONTROL_HOST = os.environ.get("PIXELNOC_HOST", "127.0.0.1")
CONTROL_PORT = int(os.environ.get("PIXELNOC_PORT", "8792"))
PAGE_SECONDS = float(os.environ.get("PIXELNOC_PAGE_SECONDS", "5"))
REFRESH_SECONDS = float(os.environ.get("PIXELNOC_REFRESH_SECONDS", "50"))
YIELD_SECONDS = float(os.environ.get("PIXELNOC_YIELD_SECONDS", "15"))
WEATHER_TTL = float(os.environ.get("PIXELNOC_WEATHER_TTL", "900"))
TICK_SECONDS = 1.0


class NocDaemon:
    def __init__(self) -> None:
        self.collector = Collector(weather_ttl=WEATHER_TTL)
        self.queue: list[dict[str, Any]] = []
        self.current_notif: dict[str, Any] | None = None
        self.notif_until = 0.0
        self.paused = False
        self.yielding = False
        self.last_gif_ts = 0.0
        self.next_refresh = 0.0
        self.last_error: str | None = None
        self.last_stats: dict[str, Any] | None = None
        self.last_weather: dict[str, Any] | None = None
        self.last_llm: dict[str, Any] | None = None
        self.last_email: dict[str, Any] | None = None
        self.last_calendar: dict[str, Any] | None = None
        self.last_sensors: dict[str, Any] | None = None
        self.push_count = 0

    # -- pixelbridge http (blocking helpers) -----------------------------
    @staticmethod
    def _get(path: str, timeout: float = 2.0) -> dict[str, Any]:
        req = urllib.request.Request(BRIDGE_URL + path, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    @staticmethod
    def _post(path: str, payload: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        req = urllib.request.Request(
            BRIDGE_URL + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    def _meta(self) -> dict[str, Any] | None:
        try:
            return self._get("/meta", timeout=2.0)
        except Exception:
            return None

    def _send_text(self, text: str) -> bool:
        payload = {"text": text, "mode": "marquee", "speed": 70, "color": "#00ff88", "source": "pixelnoc"}
        try:
            res = self._post("/text", payload, timeout=30.0)
            return bool(res.get("ok"))
        except Exception as exc:
            self.last_error = f"text push failed: {exc}"
            return False

    def _push_gif(self, gif: bytes) -> bool:
        payload = {
            "data": base64.b64encode(gif).decode(),
            "filename": "pixelnoc.gif",
            "source": "pixelnoc",
        }
        try:
            res = self._post("/image", payload, timeout=30.0)
            return bool(res.get("ok"))
        except Exception as exc:
            self.last_error = f"dashboard push failed: {exc}"
            return False

    # -- loop -------------------------------------------------------------
    async def step(self) -> None:
        if self.paused or self.current_notif is not None:
            pass  # paused still checks nothing; notifications need timing below
        now = time.time()

        if self.paused:
            return

        # Notifications have priority while they last (they are pushed as marquee text).
        if self.current_notif is not None:
            if now < self.notif_until:
                return
            self.current_notif = None
            self.next_refresh = 0.0

        meta = await asyncio.to_thread(self._meta)
        if meta is None:
            self.yielding = True
            return
        last_ext = float(meta.get("last_external_ts", 0.0))
        hold = float(meta.get("external_hold_until", 0.0))
        lock_until = max(last_ext + YIELD_SECONDS, hold)
        if now < lock_until:
            self.yielding = True
            return
        if self.yielding:
            # just got the display back — refresh immediately
            self.yielding = False
            self.next_refresh = 0.0

        if self.current_notif is None and self.queue:
            n = self.queue.pop(0)
            self.current_notif = n
            ok = await asyncio.to_thread(self._send_text, str(n.get("text", "")))
            self.notif_until = time.time() + float(n.get("duration", 10.0))
            self.next_refresh = 0.0
            if not ok:
                self.current_notif = None
                self.notif_until = 0.0
            return

        if self.last_gif_ts == 0.0 or now >= self.next_refresh:
            stats, weather, llm, email, cal, sensors = await asyncio.gather(
                asyncio.to_thread(self.collector.stats),
                asyncio.to_thread(self.collector.weather),
                asyncio.to_thread(self.collector.llm),
                asyncio.to_thread(self.collector.email),
                asyncio.to_thread(self.collector.calendar),
                asyncio.to_thread(self.collector.sensors),
            )
            self.last_stats = stats
            self.last_weather = weather
            self.last_llm = llm
            self.last_email = email
            self.last_calendar = cal
            self.last_sensors = sensors
            try:
                gif = await asyncio.to_thread(
                    render.build_dashboard_gif, dt.datetime.now(), stats, weather, PAGE_SECONDS,
                    llm, email, cal, sensors,
                )
            except Exception as exc:
                self.last_error = f"render failed: {exc}"
                self.next_refresh = time.time() + 10.0
                return
            ok = await asyncio.to_thread(self._push_gif, gif)
            if ok:
                self.last_gif_ts = time.time()
                self.next_refresh = time.time() + REFRESH_SECONDS
                self.push_count += 1
                self.last_error = None
            else:
                self.next_refresh = time.time() + 10.0

    async def run(self) -> None:
        log.info("pixelnoc started (bridge=%s, page=%.0fs, refresh=%.0fs)", BRIDGE_URL, PAGE_SECONDS, REFRESH_SECONDS)
        while True:
            try:
                await self.step()
            except Exception:
                log.exception("pixelnoc step failed")
            await asyncio.sleep(TICK_SECONDS)

    # -- status -----------------------------------------------------------
    def status(self) -> dict[str, Any]:
        now = time.time()
        return {
            "paused": self.paused,
            "yielding": self.yielding,
            "queue": [n.get("text") for n in self.queue],
            "current_notification": (self.current_notif or {}).get("text"),
            "notification_remaining_s": round(max(0.0, self.notif_until - now), 1) if self.current_notif else 0,
            "last_push_age_s": round(now - self.last_gif_ts, 1) if self.last_gif_ts else None,
            "next_refresh_in_s": round(max(0.0, self.next_refresh - now), 1) if self.next_refresh else None,
            "push_count": self.push_count,
            "page_seconds": PAGE_SECONDS,
            "refresh_seconds": REFRESH_SECONDS,
            "yield_seconds": YIELD_SECONDS,
            "last_error": self.last_error,
            "stats": self.last_stats,
            "weather": self.last_weather,
            "llm": self.last_llm,
            "email": self.last_email,
            "calendar": self.last_calendar,
            "sensors": self.last_sensors,
        }

    # -- control ----------------------------------------------------------
    def notify(self, text: str, duration: float = 10.0) -> dict[str, Any]:
        text = str(text).strip()
        if not text:
            raise ValueError("text is required")
        duration = max(1.0, min(300.0, float(duration)))
        self.queue.append({"text": text, "duration": duration})
        return {"queued": text, "duration": duration, "queue_len": len(self.queue)}

    def pause(self) -> dict[str, Any]:
        self.paused = True
        return {"paused": True}

    def resume(self) -> dict[str, Any]:
        self.paused = False
        self.next_refresh = 0.0
        return {"paused": False}

    def refresh(self) -> dict[str, Any]:
        self.next_refresh = 0.0
        return {"refresh": True}

    def clear_queue(self) -> dict[str, Any]:
        n = len(self.queue)
        self.queue.clear()
        return {"cleared": n}
