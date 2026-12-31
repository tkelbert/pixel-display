"""Data collectors for the Desk NOC: CPU/RAM/GPU/disk/uptime and weather."""

from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any


class Collector:
    def __init__(self, weather_ttl: float = 900.0):
        self._prev_idle, self._prev_total = self._cpu_times()
        self._last_cpu = 0.0
        self.weather_ttl = weather_ttl
        self._weather: dict[str, Any] | None = None
        self._weather_ts = 0.0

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
