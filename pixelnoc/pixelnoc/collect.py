"""Data collectors for the Desk NOC: host stats, weather, LLM, email, calendar, room sensors."""

from __future__ import annotations

import array
import datetime as dt
import email
import email.header
import glob
import imaplib
import json
import math
import os
import re
import subprocess
import time
import urllib.request
from email import policy
from typing import Any

DEFAULT_LLM_URL = "http://127.0.0.1:8096"


class Collector:
    def __init__(self, weather_ttl: float = 900.0, llm_ttl: float = 15.0,
                 email_ttl: float = 180.0, calendar_ttl: float = 60.0,
                 sensors_ttl: float = 4.0, ai_usage_ttl: float = 60.0):
        self._prev_idle, self._prev_total = self._cpu_times()
        self._last_cpu = 0.0
        self.weather_ttl = weather_ttl
        self._weather: dict[str, Any] | None = None
        self._weather_ts = 0.0
        self.llm_ttl = llm_ttl
        self._llm: dict[str, Any] | None = None
        self._llm_ts = 0.0
        self.email_ttl = min(email_ttl, 60.0) if email_ttl else 60.0
        self._email: dict[str, Any] | None = None
        self._email_ts = 0.0
        self.calendar_ttl = calendar_ttl
        self._calendar: dict[str, Any] | None = None
        self._calendar_ts = 0.0
        self.sensors_ttl = sensors_ttl
        self._sensors: dict[str, Any] | None = None
        self._sensors_ts = 0.0
        self._sensor_prev: bytes | None = None
        self._last_motion_ts = 0.0
        self.ai_usage_ttl = ai_usage_ttl
        self._ai_usage: dict[str, Any] | None = None
        self._ai_usage_ts = 0.0

    @staticmethod
    def _cpu_times() -> tuple[int, int]:
        try:
            with open("/proc/stat", "r", encoding="utf-8") as fh:
                parts = [int(x) for x in fh.readline().split()[1:]]
            idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
            return idle, sum(parts)
        except Exception:
            return 0, 0

    def cpu_percent(self) -> float:
        idle, total = self._cpu_times()
        di = idle - self._prev_idle
        dt = total - self._prev_total
        self._prev_idle, self._prev_total = idle, total
        if dt <= 0:
            return self._last_cpu
        self._last_cpu = max(0.0, min(100.0, 100.0 * (1.0 - di / dt)))
        return self._last_cpu

    @staticmethod
    def ram_percent() -> float:
        try:
            vals: dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    k, v = line.split(":", 1)
                    vals[k] = int(v.strip().split()[0])
            total = vals.get("MemTotal", 1)
            avail = vals.get("MemAvailable", vals.get("MemFree", 0))
            return max(0.0, min(100.0, 100.0 * (1.0 - avail / max(1, total))))
        except Exception:
            return 0.0

    @staticmethod
    def gpu() -> tuple[float | None, int | None]:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2,
            ).stdout.strip().splitlines()
            for line in out:
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2 and parts[0].isdigit():
                    temp = int(parts[1]) if parts[1].isdigit() else None
                    return float(parts[0]), temp
            return None, None
        except Exception:
            return None, None

    @staticmethod
    def disk_percent() -> float:
        try:
            st = os.statvfs("/")
            used = st.f_blocks - st.f_bfree
            return 100.0 * used / max(1, st.f_blocks)
        except Exception:
            return 0.0

    @staticmethod
    def uptime() -> float:
        try:
            with open("/proc/uptime", "r", encoding="utf-8") as fh:
                return float(fh.read().split()[0])
        except Exception:
            return 0.0

    def stats(self) -> dict[str, Any]:
        cpu = self.cpu_percent()
        gpu_u, gpu_t = self.gpu()
        return {
            "cpu": round(cpu),
            "gpu": None if gpu_u is None else round(gpu_u),
            "gpu_temp": gpu_t,
            "ram": round(self.ram_percent()),
            "disk": round(self.disk_percent()),
            "uptime": self.uptime(),
        }

    def weather(self, force: bool = False) -> dict[str, Any] | None:
        now = time.time()
        if not force and self._weather is not None and (now - self._weather_ts) < self.weather_ttl:
            return self._weather
        try:
            out = subprocess.run(
                ["curl", "-s", "-m", "8", "-A", "pixelnoc/0.1", "https://wttr.in/?format=j1"],
                capture_output=True, text=True, timeout=10,
            ).stdout
            data = json.loads(out)
            cc = data["current_condition"][0]
            today = data["weather"][0]

            def to_int(x: Any) -> int | None:
                try:
                    return int(round(float(x)))
                except Exception:
                    return None

            w = {
                "temp_f": to_int(cc.get("temp_F")),
                "feels_f": to_int(cc.get("FeelsLikeF")),
                "humidity": to_int(cc.get("humidity")),
                "hi": to_int(today.get("maxtempF")),
                "lo": to_int(today.get("mintempF")),
                "cond": ((cc.get("weatherDesc") or [{}])[0].get("value") or "").strip(),
                "fetched": now,
            }
            if w["temp_f"] is not None:
                self._weather = w
                self._weather_ts = now
                return w
        except Exception:
            pass
        return self._weather

    # ---- local LLM (llama-swap via the laptop tunnel) --------------------
    def llm(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._llm is not None and (now - self._llm_ts) < self.llm_ttl:
            return self._llm
        base = os.environ.get("PIXELNOC_LLAMASWAP_URL", DEFAULT_LLM_URL).rstrip("/")
        out: dict[str, Any] = {"ok": False, "model": None, "running": [], "models": None,
                               "error": None, "fetched": now}
        try:
            with urllib.request.urlopen(base + "/running", timeout=2.5) as resp:
                data = json.loads(resp.read().decode())
            running = data.get("running", data) if isinstance(data, dict) else data
            names: list[str] = []
            if isinstance(running, list):
                for item in running:
                    if isinstance(item, dict):
                        name = (item.get("model") or item.get("model_id") or item.get("id")
                                or item.get("name") or "")
                        if name:
                            names.append(str(name))
                    elif item:
                        names.append(str(item))
            out["ok"] = True
            out["running"] = names
            out["model"] = names[0] if names else None
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        try:
            with urllib.request.urlopen(base + "/v1/models", timeout=2.5) as resp:
                models = json.loads(resp.read().decode())
            data = models.get("data") if isinstance(models, dict) else None
            if isinstance(data, list):
                out["models"] = len(data)
                if out["ok"] and not out["running"]:
                    # alias list is long; just count models
                    pass
        except Exception:
            pass
        self._llm = out
        self._llm_ts = now
        return out

    # ---- Gmail unread summary via IMAP -----------------------------------
    @staticmethod
    def _decode_header(value: Any) -> str:
        try:
            parts = email.header.decode_header(str(value or ""))
            out = []
            for text, charset in parts:
                if isinstance(text, bytes):
                    out.append(text.decode(charset or "utf-8", errors="replace"))
                else:
                    out.append(text)
            return "".join(out).strip()
        except Exception:
            return str(value or "").strip()

    def email(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._email is not None and (now - self._email_ts) < self.email_ttl:
            return self._email
        user = os.environ.get("PIXELNOC_GMAIL_USER", "").strip()
        password = os.environ.get("PIXELNOC_GMAIL_APP_PASSWORD", "").strip()
        out: dict[str, Any] = {"ok": False, "configured": bool(user and password), "unread": 0,
                               "from": "", "subject": "", "latest_id": "", "error": None, "fetched": now}
        if not out["configured"]:
            out["error"] = "not configured"
            self._email, self._email_ts = out, now
            return out
        host = os.environ.get("PIXELNOC_GMAIL_HOST", "imap.gmail.com")
        port = int(os.environ.get("PIXELNOC_GMAIL_PORT", "993"))
        query = os.environ.get("PIXELNOC_GMAIL_QUERY", "is:unread is:important newer_than:14d").strip()
        out["query"] = query
        conn = None
        try:
            conn = imaplib.IMAP4_SSL(host, port, timeout=8)
            conn.login(user, password)
            typ, data = conn.select("INBOX", readonly=True)
            total = int(data[0]) if typ == "OK" and data and data[0] else 0
            ids: list[bytes] = []
            raw_ok = False
            if query:
                try:
                    q = '"' + query.replace('"', "") + '"'
                    typ, data = conn.search(None, "X-GM-RAW", q)
                    if typ == "OK":
                        raw_ok = True
                        ids = data[0].split() if data and data[0] else []
                except Exception:
                    raw_ok = False
            if not raw_ok:
                typ, data = conn.search(None, "UNSEEN")
                ids = data[0].split() if typ == "OK" and data and data[0] else []
            out["unread"] = len(ids)
            out["total"] = total
            target = ids[-1] if ids else None
            if target is None and total:
                typ, all_data = conn.search(None, "ALL")
                all_ids = all_data[0].split() if typ == "OK" and all_data and all_data[0] else []
                target = all_ids[-1] if all_ids else None
            if target is not None:
                num = target.decode() if isinstance(target, bytes) else str(target)
                typ, msg_data = conn.fetch(num, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])")
                if typ == "OK" and msg_data:
                    raw = next((part[1] for part in msg_data if isinstance(part, tuple)), b"")
                    msg = email.message_from_bytes(raw, policy=policy.default)
                    subj = self._decode_header(msg.get("Subject", ""))
                    frm = self._decode_header(msg.get("From", ""))
                    frm = re.sub(r"\s*<[^>]*>", "", frm).strip().strip('"')
                    out["from"] = frm[:24]
                    out["subject"] = subj[:60]
                    out["latest_id"] = str(msg.get("Message-ID") or msg.get("Message-Id") or num).strip()
            out["ok"] = True
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass
        if out["ok"] or self._email is None:
            self._email = out
        self._email_ts = now
        return out

    # ---- calendar (ICS files / URL) --------------------------------------
    @staticmethod
    def _parse_ics_dt(value: str) -> tuple[dt.datetime | None, bool]:
        s = value.strip()
        all_day = len(s) == 8 and s.isdigit()
        try:
            if all_day:
                return dt.datetime.strptime(s, "%Y%m%d"), True
            if s.endswith("Z"):
                d = dt.datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
                return d.astimezone().replace(tzinfo=None), False
            if "T" in s:
                return dt.datetime.strptime(s[:15], "%Y%m%dT%H%M%S"), False
            return dt.datetime.strptime(s[:8], "%Y%m%d"), True
        except Exception:
            return None, all_day

    def _parse_ics(self, text: str) -> list[dict[str, Any]]:
        lines: list[str] = []
        for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            if raw.startswith((" ", "\t")) and lines:
                lines[-1] += raw[1:]
            else:
                lines.append(raw)
        events: list[dict[str, Any]] = []
        cur: dict[str, Any] | None = None
        for line in lines:
            if line == "BEGIN:VEVENT":
                cur = {}
                continue
            if line == "END:VEVENT":
                if cur and cur.get("dtstart"):
                    start, all_day = self._parse_ics_dt(cur["dtstart"])
                    if start is not None:
                        end_raw = cur.get("dtend")
                        if end_raw:
                            end, _ = self._parse_ics_dt(end_raw)
                        else:
                            end = start + (dt.timedelta(days=1) if all_day else dt.timedelta(hours=1))
                        events.append({
                            "summary": cur.get("summary", "(no title)"),
                            "start": start, "end": end or start,
                            "all_day": all_day, "rrule": cur.get("rrule"),
                        })
                cur = None
                continue
            if cur is None or ":" not in line:
                continue
            key, val = line.split(":", 1)
            key = key.split(";", 1)[0].strip().upper()
            if key in ("DTSTART", "DTEND", "SUMMARY", "RRULE"):
                cur[key.lower()] = val.strip()
        return events

    @staticmethod
    def _rrule_next(ev: dict[str, Any], now: dt.datetime) -> dt.datetime | None:
        """Next start for simple DAILY/WEEKLY RRULEs (interval, count, until, byday)."""
        start: dt.datetime = ev["start"]
        end: dt.datetime = ev["end"]
        dur = end - start
        parts = {}
        for chunk in (ev.get("rrule") or "").split(";"):
            if "=" in chunk:
                k, v = chunk.split("=", 1)
                parts[k.upper()] = v
        freq = parts.get("FREQ", "").upper()
        if freq not in ("DAILY", "WEEKLY"):
            return None
        try:
            interval = max(1, int(parts.get("INTERVAL", "1") or 1))
        except ValueError:
            interval = 1
        count = int(parts["COUNT"]) if parts.get("COUNT", "").isdigit() else None
        until = None
        if parts.get("UNTIL"):
            until, _ = Collector._parse_ics_dt(parts["UNTIL"])
        if freq == "DAILY":
            for i in range(800):
                if count is not None and i >= count:
                    return None
                cand = start + dt.timedelta(days=i * interval)
                if until is not None and cand > until:
                    return None
                if cand + dur >= now:
                    return cand
            return None
        day_map = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
        days = {day_map[d[-2:].upper()] for d in parts.get("BYDAY", "").split(",")
                if d[-2:].upper() in day_map}
        if not days:
            days = {start.weekday()}
        week0 = start - dt.timedelta(days=start.weekday())
        seen = 0
        for w in range(800):
            base = week0 + dt.timedelta(weeks=w * interval)
            for d in sorted(days):
                occ = base + dt.timedelta(days=d)
                occ = occ.replace(hour=start.hour, minute=start.minute, second=start.second)
                if occ < start:
                    continue
                seen += 1
                if count is not None and seen > count:
                    return None
                if until is not None and occ > until:
                    return None
                if occ + dur >= now:
                    return occ
        return None

    def calendar(self, force: bool = False) -> dict[str, Any]:
        now_ts = time.time()
        if not force and self._calendar is not None and (now_ts - self._calendar_ts) < self.calendar_ttl:
            return self._calendar
        now = dt.datetime.now()
        paths = []
        default_files = "~/pixelnoc/calendar.ics:~/.local/share/evolution/calendar/system/calendar.ics"
        files_env = os.environ.get("PIXELNOC_ICS_FILES", default_files)
        for part in files_env.split(":"):
            part = os.path.expanduser(part.strip())
            if not part:
                continue
            matches = glob.glob(part)
            paths.extend(matches if matches else ([part] if os.path.isfile(part) else []))
        url = os.environ.get("PIXELNOC_ICS_URL", "").strip()
        texts: list[str] = []
        for p in paths:
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                    if "BEGIN:VEVENT" in text:
                        texts.append(text)
            except OSError:
                pass
        out_err: str | None = None
        if url:
            try:
                with urllib.request.urlopen(url, timeout=6) as resp:
                    text = resp.read().decode("utf-8", errors="replace")
                    if "BEGIN:VEVENT" in text:
                        texts.append(text)
            except Exception as exc:
                out_err = f"{type(exc).__name__}: {exc}"
        tb_events = self._thunderbird_events(now)
        out: dict[str, Any] = {"ok": True, "configured": bool(texts or tb_events or paths or url),
                               "event": None, "events": [], "error": None, "fetched": now_ts}
        if not texts and not tb_events:
            if not out["configured"]:
                out["error"] = "no calendar files"
            elif out_err:
                out["error"] = out_err
            self._calendar, self._calendar_ts = out, now_ts
            return out
        occurrences: list[dict[str, Any]] = []
        try:
            for text in texts:
                for ev in self._parse_ics(text):
                    start = ev["start"]
                    end = ev["end"]
                    duration = end - start
                    if end < now:
                        if not ev.get("rrule"):
                            continue
                        nxt = self._rrule_next(ev, now)
                        if nxt is None:
                            continue
                        start, end = nxt, nxt + duration
                    occurrences.append({"summary": ev["summary"], "start": start, "end": end,
                                        "all_day": ev["all_day"], "ongoing": start <= now < end})
            occurrences.extend(tb_events)
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        if out_err and not occurrences:
            out["error"] = out_err
        occurrences.sort(key=lambda o: (0 if o["ongoing"] else 1, o["start"]))
        def _ev_pub(o: dict[str, Any]) -> dict[str, Any]:
            return {
                "summary": o["summary"],
                "start_ts": o["start"].timestamp(),
                "end_ts": o["end"].timestamp(),
                "all_day": o["all_day"],
                "ongoing": o["ongoing"],
                "start_iso": o["start"].isoformat(timespec="minutes"),
            }
        out["events"] = [_ev_pub(o) for o in occurrences[:20]]
        if out["events"]:
            out["event"] = out["events"][0]
        self._calendar, self._calendar_ts = out, now_ts
        return out

    def _thunderbird_events(self, now: dt.datetime) -> list[dict[str, Any]]:
        """Upcoming events from Thunderbird's cached calendar stores (Owl/O365, CalDAV, local)."""
        import sqlite3
        base = os.path.expanduser(os.environ.get("PIXELNOC_THUNDERBIRD_DIR", "~/.thunderbird"))
        out: list[dict[str, Any]] = []
        for db in glob.glob(os.path.join(base, "*", "calendar-data", "cache.sqlite")):
            try:
                conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
                try:
                    rows = conn.execute(
                        "select title, event_start, event_end from cal_events").fetchall()
                finally:
                    conn.close()
            except Exception:
                continue
            for title, start_us, end_us in rows:
                try:
                    start = dt.datetime.fromtimestamp(float(start_us) / 1_000_000.0)
                    end = dt.datetime.fromtimestamp(float(end_us) / 1_000_000.0)
                except Exception:
                    continue
                if end < now:
                    continue
                out.append({"summary": str(title or "(no title)"), "start": start, "end": end,
                            "all_day": False, "ongoing": start <= now < end})
        return out

    # ---- room sensors (ESP32-S3 UVC camera luma / motion) ----------------
    def sensors(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._sensors is not None and (now - self._sensors_ts) < self.sensors_ttl:
            return self._sensors
        dev = os.environ.get("PIXELNOC_CAMERA", "/dev/video0")
        out: dict[str, Any] = {"ok": False, "luma": None, "level": None, "motion": False,
                               "presence": "unknown", "last_motion_age_s": None,
                               "device": dev, "error": None, "fetched": now}
        try:
            res = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "v4l2",
                 "-video_size", "640x480", "-i", dev, "-frames:v", "1",
                 "-vf", "scale=32:32:flags=area", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                capture_output=True, timeout=8,
            )
            raw = res.stdout
            if res.returncode != 0 or len(raw) < 32 * 32 * 3:
                err = res.stderr.decode(errors="replace").strip().splitlines()
                raise RuntimeError(err[-1] if err else f"ffmpeg rc={res.returncode}")
            raw = raw[-32 * 32 * 3:]
            luma = sum(0.299 * raw[i] + 0.587 * raw[i + 1] + 0.114 * raw[i + 2]
                       for i in range(0, len(raw), 12)) / (len(raw) / 12)
            motion = False
            if self._sensor_prev is not None and len(self._sensor_prev) == len(raw):
                diff = sum(abs(a - b) for a, b in zip(raw[::12], self._sensor_prev[::12])) / max(1, len(raw[::12]))
                motion = diff > 4.0
                if motion:
                    self._last_motion_ts = now
            self._sensor_prev = raw
            level = "dark" if luma < 20 else ("dim" if luma < 55 else "bright")
            age = (now - self._last_motion_ts) if self._last_motion_ts else None
            out.update({"ok": True, "luma": round(luma, 1), "level": level,
                        "motion": bool(age is not None and age < 10),
                        "presence": "motion" if (age is not None and age < 90) else "quiet",
                        "last_motion_age_s": round(age, 1) if age is not None else None})
            if age is not None and age < 90:
                out["presence"] = "motion" if age < 12 else "recent"
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
            if self._sensors is not None and self._sensors.get("ok"):
                stale = dict(self._sensors)
                stale["error"] = out["error"]
                stale["fetched"] = now
                self._sensors, self._sensors_ts = stale, now
                return stale
        self._sensors, self._sensors_ts = out, now
        return out

    # ---- GitHub notifications ---------------------------------------------
    def github_notifications(self) -> dict[str, Any]:
        token = os.environ.get("PIXELNOC_GITHUB_TOKEN", "").strip()
        out: dict[str, Any] = {"ok": False, "items": [], "error": None}
        try:
            if token:
                req = urllib.request.Request(
                    "https://api.github.com/notifications?all=false&participating=false&per_page=50",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "pixelnoc/0.1",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode())
            else:
                res = subprocess.run(
                    ["gh", "api", "notifications?all=false&participating=false&per_page=50"],
                    capture_output=True, text=True, timeout=12,
                )
                if res.returncode != 0:
                    raise RuntimeError((res.stderr or res.stdout).strip()[:160] or "gh api failed")
                data = json.loads(res.stdout or "[]")
            items = []
            for n in data if isinstance(data, list) else []:
                if not isinstance(n, dict):
                    continue
                subj = n.get("subject") or {}
                repo = n.get("repository") or {}
                items.append({
                    "id": str(n.get("id") or ""),
                    "repo": str(repo.get("full_name") or ""),
                    "title": str(subj.get("title") or ""),
                    "type": str(subj.get("type") or ""),
                    "reason": str(n.get("reason") or ""),
                    "updated_at": str(n.get("updated_at") or ""),
                })
            out.update({"ok": True, "items": items})
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        return out

    # ---- AI subscription usage (local ai-usage CLI) ------------------------
    def ai_usage(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._ai_usage is not None and (now - self._ai_usage_ts) < self.ai_usage_ttl:
            return self._ai_usage
        from .usage import collect_ai_usage
        fresh = collect_ai_usage()
        if fresh.get("ok") or self._ai_usage is None:
            self._ai_usage = fresh
        else:
            stale = dict(self._ai_usage)
            stale["error"] = fresh.get("error")
            stale["stale"] = True
            self._ai_usage = stale
        self._ai_usage_ts = now
        return self._ai_usage

    # ---- desktop music detection (PipeWire/PulseAudio sink inputs) --------
    @staticmethod
    def _sink_monitors() -> dict[str, str]:
        """Map sink id -> monitor source name from pactl."""
        try:
            res = subprocess.run(["pactl", "list", "short", "sinks"],
                                 capture_output=True, text=True, timeout=3)
            out: dict[str, str] = {}
            for line in res.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    out[parts[0]] = parts[1] + ".monitor"
            return out
        except Exception:
            return {}

    @staticmethod
    def _monitor_rms(monitor: str, seconds: float = 0.4) -> float | None:
        """RMS of the monitor source (s16le mono 8 kHz); None if measurement failed."""
        try:
            res = subprocess.run(
                ["timeout", str(seconds), "parec", "--device", monitor,
                 "--format", "s16le", "--rate", "8000", "--channels", "1",
                 "--latency-msec", "100"],
                capture_output=True, timeout=seconds + 1.5,
            )
            raw = res.stdout
            if len(raw) < 2:
                return None
            samples = array.array("h")
            samples.frombytes(raw[: len(raw) // 2 * 2])
            if not samples:
                return None
            return math.sqrt(sum(s * s for s in samples) / len(samples))
        except Exception:
            return None

    def music(self) -> dict[str, Any]:
        out: dict[str, Any] = {"playing": False, "app": "", "title": "",
                               "silent": False, "level": None, "error": None}
        try:
            res = subprocess.run(["pactl", "list", "sink-inputs"], capture_output=True, text=True, timeout=3)
            if res.returncode != 0:
                out["error"] = (res.stderr or "").strip()[:140] or f"pactl rc={res.returncode}"
                return out
            active: list[tuple[str, str, str]] = []
            for block in res.stdout.split("Sink Input #")[1:]:
                if "Corked: no" not in block:
                    continue
                app = re.search(r'application\.name = "([^"]*)"', block)
                title = re.search(r'(?:media\.name|media\.title) = "([^"]*)"', block)
                sink = re.search(r"^\s*Sink:\s*(\d+)", block, re.MULTILINE)
                active.append((sink.group(1) if sink else "",
                               app.group(1) if app else "",
                               title.group(1) if title else ""))
            if not active:
                return out
            monitors = self._sink_monitors()
            # Measure actual signal level: an idle sink-input (e.g. fluidsynth.service
            # keeping an uncorked ALSA stream open) is uncorked but emits pure silence.
            seen: set[str] = set()
            for sink_id, app, title in active:
                monitor = monitors.get(sink_id) or monitors.get("")
                if monitor and monitor in seen:
                    continue
                rms = self._monitor_rms(monitor) if monitor else None
                if rms is None:
                    # Cannot sample the monitor: fall back to the old uncorked heuristic.
                    out.update({"playing": True, "app": app, "title": title})
                    return out
                if monitor:
                    seen.add(monitor)
                out["level"] = round(rms, 1)
                if rms > 40.0:
                    out.update({"playing": True, "app": app, "title": title})
                    return out
            out["app"], out["title"] = active[0][1], active[0][2]
            out["silent"] = True
            return out
        except FileNotFoundError:
            out["error"] = "pactl not installed"
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        return out
