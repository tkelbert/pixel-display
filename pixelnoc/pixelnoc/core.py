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
from pathlib import Path
from typing import Any

from . import render
from .collect import Collector

log = logging.getLogger("pixelnoc")

BRIDGE_URL = os.environ.get("PIXELBRIDGE_URL", "http://127.0.0.1:8787").rstrip("/")
CONTROL_HOST = os.environ.get("PIXELNOC_HOST", "127.0.0.1")
CONTROL_PORT = int(os.environ.get("PIXELNOC_PORT", "8792"))
PAGE_SECONDS = float(os.environ.get("PIXELNOC_PAGE_SECONDS", "5"))
REFRESH_SECONDS = float(os.environ.get("PIXELNOC_REFRESH_SECONDS", "70"))
YIELD_SECONDS = float(os.environ.get("PIXELNOC_YIELD_SECONDS", "15"))
WEATHER_TTL = float(os.environ.get("PIXELNOC_WEATHER_TTL", "900"))
TICK_SECONDS = 1.0
ALERT_MINUTES = float(os.environ.get("PIXELNOC_ALERT_MINUTES", "10"))
ALERT_DISABLE = os.environ.get("PIXELNOC_ALERT_DISABLE", "").strip().lower() in ("1", "true", "yes", "on")
ALERT_ICON = os.environ.get("PIXELNOC_ALERT_ICON", "bell")
ALERT_PRIORITY = int(os.environ.get("PIXELNOC_ALERT_PRIORITY", "9"))
ALERT_SECONDS = float(os.environ.get("PIXELNOC_ALERT_SECONDS", "12"))
ALERT_STATE = Path(os.environ.get("PIXELNOC_ALERT_STATE", os.path.expanduser("~/pixelnoc/alerted.json")))

AUTO_BRIGHTNESS = os.environ.get("PIXELNOC_AUTO_BRIGHTNESS", "1").strip().lower() not in ("0", "false", "no", "off", "")
BRIGHT_LEVEL = int(os.environ.get("PIXELNOC_BRIGHT_LEVEL", "45"))
DIM_LEVEL = int(os.environ.get("PIXELNOC_DIM_LEVEL", "8"))
DARK_LUMA = float(os.environ.get("PIXELNOC_DARK_LUMA", "22"))
DARK_DELAY = float(os.environ.get("PIXELNOC_DARK_DELAY", "15"))
EMPTY_DELAY = float(os.environ.get("PIXELNOC_EMPTY_DELAY", "600"))
SENSOR_POLL_SECONDS = float(os.environ.get("PIXELNOC_SENSOR_POLL_SECONDS", "4"))

MUSIC_ENABLE = os.environ.get("PIXELNOC_MUSIC_ENABLE", "1").strip().lower() not in ("0", "false", "no", "off", "")
MUSIC_SCENE_TYPE = int(os.environ.get("PIXELNOC_MUSIC_SCENE_TYPE", "1"))
MUSIC_SENSITIVITY = int(os.environ.get("PIXELNOC_MUSIC_SENSITIVITY", "60"))
MUSIC_POLL_SECONDS = float(os.environ.get("PIXELNOC_MUSIC_POLL_SECONDS", "4"))
MUSIC_REQUIRED_POLLS = int(os.environ.get("PIXELNOC_MUSIC_REQUIRED_POLLS", "2"))
MUSIC_HOLD_SECONDS = float(os.environ.get("PIXELNOC_MUSIC_HOLD_SECONDS", "60"))
MUSIC_HOLD_REFRESH = float(os.environ.get("PIXELNOC_MUSIC_HOLD_REFRESH", "20"))

GITHUB_ENABLE = os.environ.get("PIXELNOC_GITHUB_ENABLE", "1").strip().lower() not in ("0", "false", "no", "off", "")
GITHUB_POLL_SECONDS = float(os.environ.get("PIXELNOC_GITHUB_POLL", "60"))
GITHUB_STATE = Path(os.environ.get("PIXELNOC_GITHUB_STATE", os.path.expanduser("~/pixelnoc/github_seen.json")))

EMAIL_ALERT_ENABLE = os.environ.get("PIXELNOC_EMAIL_ALERT", "1").strip().lower() not in ("0", "false", "no", "off", "")
EMAIL_ALERT_POLL = float(os.environ.get("PIXELNOC_EMAIL_ALERT_POLL", "60"))
EMAIL_STATE = Path(os.environ.get("PIXELNOC_EMAIL_STATE", os.path.expanduser("~/pixelnoc/email_seen.json")))

AI_USAGE_ENABLE = os.environ.get("PIXELNOC_AI_USAGE_ENABLE", "1").strip().lower() not in ("0", "false", "no", "off", "")
AI_USAGE_POLL = float(os.environ.get("PIXELNOC_AI_USAGE_POLL", "60"))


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
        self.alerted: dict[str, float] = {}
        self.last_alert: dict[str, Any] | None = None
        self._next_alert_check = 0.0
        self._load_alerted()
        self._started = time.time()
        self._next_sensor_poll = 0.0
        self.brightness_mode: str | None = None
        self.last_brightness_change: dict[str, Any] | None = None
        self._dark_since: float | None = None
        self._next_music_poll = 0.0
        self._next_music_hold = 0.0
        self._music_streak = 0
        self.music_active = False
        self.music_started = 0.0
        self.music_info: dict[str, Any] | None = None
        self._next_github_poll = 0.0
        self.github_last: dict[str, Any] | None = None
        self.last_github_alert: dict[str, Any] | None = None
        self.github_seen, self._github_has_state = self._load_github_seen()
        self._next_email_poll = 0.0
        self.email_alert_enabled = EMAIL_ALERT_ENABLE
        self.email_seen, self._email_has_state = self._load_email_seen()
        self.last_email_alert: dict[str, Any] | None = None
        self.email_alert_last: dict[str, Any] | None = None
        self.auto_brightness_enabled = AUTO_BRIGHTNESS
        self.music_enabled = MUSIC_ENABLE
        self.last_ai_usage: dict[str, Any] | None = None
        self._next_ai_usage_poll = 0.0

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

    # -- calendar alerts --------------------------------------------------
    def _load_alerted(self) -> None:
        try:
            data = json.loads(ALERT_STATE.read_text())
            if isinstance(data, dict):
                self.alerted = {str(k): float(v) for k, v in data.items()}
        except Exception:
            self.alerted = {}

    def _save_alerted(self) -> None:
        try:
            ALERT_STATE.parent.mkdir(parents=True, exist_ok=True)
            tmp = ALERT_STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.alerted))
            os.replace(tmp, ALERT_STATE)
        except Exception as exc:
            log.warning("could not save alert state: %s", exc)

    def _prune_alerted(self, now: float) -> None:
        self.alerted = {k: v for k, v in self.alerted.items() if v > now - 86400.0}

    def _post_notify(self, payload: dict[str, Any]) -> bool:
        try:
            req = urllib.request.Request(
                BRIDGE_URL + "/notify", data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                return bool(json.loads(resp.read().decode()).get("ok"))
        except Exception as exc:
            log.warning("calendar alert push failed: %s", exc)
            return False

    async def _check_alerts(self, now: float) -> None:
        if ALERT_DISABLE or ALERT_MINUTES <= 0:
            return
        try:
            cal = await asyncio.to_thread(self.collector.calendar)
        except Exception:
            return
        if not cal:
            return
        events = cal.get("events") or ([cal["event"]] if cal.get("event") else [])
        if not events:
            return
        window = ALERT_MINUTES * 60.0
        pending: list[tuple[dict[str, Any], float]] = []
        for ev in events[:15]:
            if ev.get("all_day") or ev.get("ongoing"):
                continue
            try:
                start = float(ev.get("start_ts") or 0)
            except (TypeError, ValueError):
                continue
            delta = start - now
            if 0 < delta <= window:
                key = f"{int(round(start))}:{ev.get('summary', '')}"
                if key not in self.alerted:
                    pending.append((ev, delta))
        if not pending:
            return
        meta = await asyncio.to_thread(self._meta)
        if meta is None or not meta.get("connected"):
            return  # don't queue alerts that would fire stale once the display is back
        changed = False
        for ev, delta in pending:
            start = float(ev.get("start_ts") or 0)
            key = f"{int(round(start))}:{ev.get('summary', '')}"
            mins = max(1, int(round(delta / 60.0)))
            summary = str(ev.get("summary") or "Meeting").strip()
            text = f"{summary} in {mins} min"
            ok = await asyncio.to_thread(self._post_notify, {
                "text": text[:120], "icon": ALERT_ICON, "priority": ALERT_PRIORITY,
                "duration": ALERT_SECONDS, "color": "#ffd23f", "source": "notify",
            })
            if ok:
                self.alerted[key] = start
                self.last_alert = {"text": text, "key": key, "sent": now}
                changed = True
                log.info("calendar alert: %s in %d min", summary, mins)
        if changed:
            self._prune_alerted(now)
            await asyncio.to_thread(self._save_alerted)

    # -- GitHub notification trigger --------------------------------------
    def _load_github_seen(self) -> tuple[dict[str, float], bool]:
        try:
            data = json.loads(GITHUB_STATE.read_text())
            if isinstance(data, dict):
                return {str(k): float(v) for k, v in data.items()}, True
        except Exception:
            pass
        return {}, False

    def _save_github_seen(self) -> None:
        try:
            GITHUB_STATE.parent.mkdir(parents=True, exist_ok=True)
            now = time.time()
            self.github_seen = {k: v for k, v in self.github_seen.items() if v > now - 14 * 86400}
            tmp = GITHUB_STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.github_seen))
            os.replace(tmp, GITHUB_STATE)
        except Exception as exc:
            log.warning("could not save github state: %s", exc)

    def _bridge_post_ok(self, path: str, payload: dict[str, Any], timeout: float = 8.0) -> bool:
        try:
            return bool(self._post(path, payload, timeout=timeout).get("ok", False))
        except Exception as exc:
            log.debug("bridge call %s failed: %s", path, exc)
            return False

    async def _github_tick(self, now: float) -> None:
        if not GITHUB_ENABLE or now < self._next_github_poll:
            return
        self._next_github_poll = now + GITHUB_POLL_SECONDS
        res = await asyncio.to_thread(self.collector.github_notifications)
        items = res.get("items") or [] if res.get("ok") else []
        self.github_last = {"ok": bool(res.get("ok")), "count": len(items),
                            "error": res.get("error"), "fetched": now}
        if not res.get("ok"):
            return
        if not self._github_has_state:
            self.github_seen = {str(i.get("id")): now for i in items if i.get("id")}
            self._github_has_state = True
            await asyncio.to_thread(self._save_github_seen)
            return
        new = [i for i in items if str(i.get("id")) not in self.github_seen]
        for i in items:
            if i.get("id"):
                self.github_seen[str(i.get("id"))] = now
        if new:
            meta = await asyncio.to_thread(self._meta)
            if meta and meta.get("connected") and not self.music_active:
                if len(new) == 1:
                    it = new[0]
                    repo = str(it.get("repo") or "")
                    title = str(it.get("title") or it.get("type") or "notification")
                    text = f"GitHub {repo}: {title}" if repo else f"GitHub: {title}"
                else:
                    repos = sorted({str(i.get("repo")) for i in new if i.get("repo")})
                    suffix = f" ({repos[0]})" if len(repos) == 1 else (f" ({len(repos)} repos)" if repos else "")
                    text = f"GitHub: {len(new)} new notifications{suffix}"
                payload = {"text": text[:120], "icon": "chat", "priority": 6,
                           "duration": 10, "source": "notify"}
                if await asyncio.to_thread(self._post_notify, payload):
                    self.last_github_alert = {"text": payload["text"], "count": len(new), "sent": now}
                    log.info("github notification: %s", payload["text"])
        await asyncio.to_thread(self._save_github_seen)

    # -- important mail trigger ---------------------------------------------
    def _load_email_seen(self) -> tuple[dict[str, Any], bool]:
        try:
            data = json.loads(EMAIL_STATE.read_text())
            if isinstance(data, dict):
                return dict(data), True
        except Exception:
            pass
        return {}, False

    def _save_email_seen(self) -> None:
        try:
            EMAIL_STATE.parent.mkdir(parents=True, exist_ok=True)
            tmp = EMAIL_STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.email_seen))
            os.replace(tmp, EMAIL_STATE)
        except Exception as exc:
            log.warning("could not save email state: %s", exc)

    async def _email_tick(self, now: float) -> None:
        if not self.email_alert_enabled or now < self._next_email_poll:
            return
        self._next_email_poll = now + EMAIL_ALERT_POLL
        res = await asyncio.to_thread(self.collector.email)
        self.email_alert_last = {"ok": bool(res.get("ok")), "unread": res.get("unread"),
                                 "error": res.get("error"), "fetched": now}
        if not res.get("ok"):
            return
        latest_id = str(res.get("latest_id") or "")
        if not latest_id:
            return
        if not self._email_has_state:
            self.email_seen = {"latest_id": latest_id, "ts": now}
            self._email_has_state = True
            await asyncio.to_thread(self._save_email_seen)
            return
        if latest_id == str(self.email_seen.get("latest_id") or ""):
            return
        self.email_seen = {"latest_id": latest_id, "ts": now}
        await asyncio.to_thread(self._save_email_seen)
        if int(res.get("unread") or 0) <= 0:
            return
        meta = await asyncio.to_thread(self._meta)
        if not (meta and meta.get("connected")) or self.music_active:
            return
        frm = str(res.get("from") or "").strip() or "unknown sender"
        subj = str(res.get("subject") or "").strip()
        text = f"Mail: {frm}" + (f": {subj}" if subj else "")
        payload = {"text": text[:120], "icon": "mail", "priority": 7,
                   "duration": 10, "source": "notify"}
        if await asyncio.to_thread(self._post_notify, payload):
            self.last_email_alert = {"text": payload["text"], "from": frm, "subject": subj, "sent": now}
            log.info("email alert: %s", payload["text"])

    # -- runtime automation toggles ----------------------------------------
    def automation_status(self) -> dict[str, bool]:
        return {"auto_brightness": bool(self.auto_brightness_enabled),
                "music": bool(self.music_enabled)}

    def set_automation(self, body: dict[str, Any]) -> dict[str, Any]:
        if "auto_brightness" in body:
            self.auto_brightness_enabled = bool(body["auto_brightness"])
        if "music" in body:
            self.music_enabled = bool(body["music"])
        return {"automation": self.automation_status()}

    # -- music -> native mic sync scene ------------------------------------
    async def _music_tick(self, now: float) -> None:
        if now < self._next_music_poll:
            return
        self._next_music_poll = now + MUSIC_POLL_SECONDS
        if not self.music_enabled:
            if self.music_active:
                await asyncio.to_thread(self._bridge_post_ok, "/hold", {"clear": True, "source": "pixelnoc"})
                await asyncio.to_thread(self._bridge_post_ok, "/music", {"action": "stop", "source": "pixelnoc"})
                self.music_active = False
                self.next_refresh = 0.0
                log.info("music automation disabled: restoring dashboard")
            return
        info = await asyncio.to_thread(self.collector.music)
        self.music_info = {"playing": bool(info.get("playing")), "app": info.get("app") or "",
                           "title": info.get("title") or "", "error": info.get("error")}
        if info.get("playing"):
            self._music_streak += 1
        else:
            self._music_streak = 0
        if not self.music_active:
            if self._music_streak >= max(1, MUSIC_REQUIRED_POLLS):
                meta = await asyncio.to_thread(self._meta)
                if meta and meta.get("connected"):
                    ok = await asyncio.to_thread(self._bridge_post_ok, "/music", {
                        "action": "scene", "type": MUSIC_SCENE_TYPE,
                        "sensitivity": MUSIC_SENSITIVITY, "source": "pixelnoc",
                    })
                    if ok:
                        await asyncio.to_thread(self._bridge_post_ok, "/hold", {
                            "seconds": MUSIC_HOLD_SECONDS, "source": "pixelnoc",
                        })
                        self.music_active = True
                        self.music_started = now
                        self._next_music_hold = now + MUSIC_HOLD_REFRESH
                        log.info("music playing (%s): switching to native mic sync scene %d",
                                 info.get("app") or "audio", MUSIC_SCENE_TYPE)
        else:
            if not info.get("playing"):
                await asyncio.to_thread(self._bridge_post_ok, "/hold", {"clear": True, "source": "pixelnoc"})
                await asyncio.to_thread(self._bridge_post_ok, "/music", {"action": "stop", "source": "pixelnoc"})
                self.music_active = False
                self.next_refresh = 0.0
                log.info("music stopped: restoring dashboard")
            elif now >= self._next_music_hold:
                self._next_music_hold = now + MUSIC_HOLD_REFRESH
                await asyncio.to_thread(self._bridge_post_ok, "/hold", {
                    "seconds": MUSIC_HOLD_SECONDS, "source": "pixelnoc",
                })

    # -- presence-aware auto brightness ------------------------------------
    async def _brightness_tick(self, now: float) -> None:
        if not self.auto_brightness_enabled or self.music_active or now < self._next_sensor_poll:
            return
        self._next_sensor_poll = now + SENSOR_POLL_SECONDS
        sens = await asyncio.to_thread(self.collector.sensors)
        if not sens or not sens.get("ok") or sens.get("error"):
            return
        self.last_sensors = sens
        luma = float(sens.get("luma") or 0.0)
        age_raw = sens.get("last_motion_age_s")
        age = None if age_raw is None else float(age_raw)
        presence = str(sens.get("presence") or "quiet")
        motion_now = presence == "motion" or (age is not None and age < 8.0)
        if motion_now:
            self._dark_since = None
        elif luma <= DARK_LUMA:
            if self._dark_since is None:
                self._dark_since = now
        else:
            self._dark_since = None
        empty = ((age is not None and age >= EMPTY_DELAY)
                 or (age is None and (now - self._started) >= EMPTY_DELAY))
        want_dim = empty or (self._dark_since is not None and (now - self._dark_since) >= DARK_DELAY)
        if motion_now:
            want_dim = False
        if luma >= DARK_LUMA + 8.0:
            want_dim = empty
        target = "dim" if want_dim else "bright"
        if target == self.brightness_mode:
            return
        meta = await asyncio.to_thread(self._meta)
        if not meta or not meta.get("connected"):
            return
        value = DIM_LEVEL if target == "dim" else BRIGHT_LEVEL
        ok = await asyncio.to_thread(self._bridge_post_ok, "/brightness", {
            "value": value, "source": "pixelnoc",
        })
        if ok:
            reason = "empty" if empty else ("dark" if target == "dim" else ("motion" if motion_now else "light"))
            self.brightness_mode = target
            self.last_brightness_change = {"mode": target, "value": value, "reason": reason, "at": now}
            log.info("brightness -> %d (%s; %s, luma %.0f, motion age %s)",
                     value, target, reason, luma, "never" if age is None else f"{age:.0f}s")

    async def _ai_usage_tick(self, now: float) -> None:
        if not AI_USAGE_ENABLE or now < self._next_ai_usage_poll:
            return
        self._next_ai_usage_poll = now + AI_USAGE_POLL
        self.last_ai_usage = await asyncio.to_thread(self.collector.ai_usage)

    # -- loop -------------------------------------------------------------
    async def step(self) -> None:
        if self.paused or self.current_notif is not None:
            pass  # paused still checks nothing; notifications need timing below
        now = time.time()

        await self._ai_usage_tick(now)
        if not ALERT_DISABLE and ALERT_MINUTES > 0 and now >= self._next_alert_check:
            self._next_alert_check = now + 15.0
            await self._check_alerts(now)
        await self._github_tick(now)
        await self._email_tick(now)
        await self._music_tick(now)
        await self._brightness_tick(now)
        if self.music_active:
            return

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

        if now >= self.next_refresh:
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
            usage = self.last_ai_usage
            if usage is None:
                usage = await asyncio.to_thread(self.collector.ai_usage)
                self.last_ai_usage = usage
            try:
                gif = await asyncio.to_thread(
                    render.build_dashboard_gif, dt.datetime.now(), stats, weather, PAGE_SECONDS,
                    llm, email, cal, sensors, usage,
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
            "ai_usage": self.last_ai_usage,
            "calendar_alerts": {
                "enabled": not ALERT_DISABLE and ALERT_MINUTES > 0,
                "minutes": ALERT_MINUTES,
                "priority": ALERT_PRIORITY,
                "alerted_count": len(self.alerted),
                "last": self.last_alert,
            },
            "automation": self.automation_status(),
            "brightness_automation": {
                "enabled": self.auto_brightness_enabled,
                "mode": self.brightness_mode,
                "bright_level": BRIGHT_LEVEL,
                "dim_level": DIM_LEVEL,
                "dark_luma": DARK_LUMA,
                "dark_delay": DARK_DELAY,
                "empty_delay": EMPTY_DELAY,
                "last": self.last_brightness_change,
            },
            "music": {
                "enabled": self.music_enabled,
                "active": self.music_active,
                "playing": bool((self.music_info or {}).get("playing")),
                "app": (self.music_info or {}).get("app"),
                "title": (self.music_info or {}).get("title"),
                "scene_type": MUSIC_SCENE_TYPE,
                "sensitivity": MUSIC_SENSITIVITY,
                "last": self.music_info,
            },
            "github": {
                "enabled": GITHUB_ENABLE,
                "last": self.github_last,
                "last_alert": self.last_github_alert,
                "seen": len(self.github_seen),
            },
            "email_alert": {
                "enabled": self.email_alert_enabled,
                "last": self.email_alert_last,
                "last_alert": self.last_email_alert,
                "seen": self.email_seen,
            },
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
