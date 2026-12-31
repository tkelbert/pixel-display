"""Collect unified AI subscription & API usage: ai-usage + OpenCode Desktop + live quotas."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_AI_USAGE_CMD = "~/api_analyzer/ai-usage/ai-usage"
AI_USAGE_TIMEOUT = 25.0

OPENCODE_DB_PATH = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "opencode" / "opencode.db"
OPENCODE_SERVICE_JSON = Path.home() / ".config" / "opencode" / "service.json"
CODEX_AUTH_JSON = Path.home() / ".codex" / "auth.json"
CLAUDE_LIVE_JSON = Path.home() / ".cache" / "claude-screen" / "usage" / "claude_live.json"
OPENAI_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"

DEFAULT_CLAUDE_BUDGET = int(os.environ.get("PIXELNOC_CLAUDE_5H_BUDGET", "1500000"))
DEFAULT_GEMINI_BUDGET = int(os.environ.get("PIXELNOC_GEMINI_5H_BUDGET", "2000000"))

PROVIDER_ORDER = ("opencode", "claude", "antigravity", "openai", "deepseek")
PROVIDER_META: dict[str, dict[str, str]] = {
    "opencode": {"name": "OpenCode Go", "short": "OPENCODE", "code": "OC", "kind": "subscription", "color": "#EC4899"},
    "claude": {"name": "Claude", "short": "CLAUDE", "code": "CL", "kind": "subscription", "color": "#F59E0B"},
    "antigravity": {"name": "Google AI Ultra", "short": "GEMINI", "code": "GM", "kind": "subscription", "color": "#38BDF8"},
    "openai": {"name": "ChatGPT Codex", "short": "OPENAI", "code": "OA", "kind": "subscription", "color": "#10A37F"},
    "deepseek": {"name": "DeepSeek API", "short": "DEEPSEEK", "code": "DS", "kind": "api", "color": "#818CF8"},
}

# Map OpenCode DB providerID -> normalized provider id
OPENCODE_DB_MAP: dict[str, str] = {
    "opencode-go": "opencode",
    "google-ai-plan": "antigravity",
    "openai": "openai",
    "claude-agent": "claude",
    "deepseek": "deepseek",
}


def _run_json(cmd: str, args: list[str], timeout: float) -> dict[str, Any]:
    res = subprocess.run([cmd, *args], capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        lines = ((res.stderr or "") + "\n" + (res.stdout or "")).strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f"ai-usage rc={res.returncode}")
    data = json.loads(res.stdout or "{}")
    if not isinstance(data, dict):
        raise RuntimeError("ai-usage returned non-object JSON")
    return data


def _window(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    return {
        "tokens": int(src.get("total_tokens") or 0),
        "requests": int(src.get("requests") or 0),
        "cost_usd": float(src.get("cost_usd") or 0.0),
        "cache_hit_ratio": float(src.get("cache_hit_ratio") or 0.0),
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _to_sec(value: Any) -> float | None:
    v = _number(value)
    if v is None or v <= 0:
        return None
    return v / 1000.0 if v > 1e12 else v


def _balance(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    balances = src.get("balances") if isinstance(src.get("balances"), list) else []
    primary = next((b for b in balances if isinstance(b, dict) and b.get("currency") == "USD"),
                   balances[0] if balances and isinstance(balances[0], dict) else None)
    total = _number(primary.get("total_balance")) if primary else None
    return {
        "status": src.get("status"),
        "available": bool(src.get("is_available")),
        "total": total,
        "currency": str(primary.get("currency") or "USD") if primary else "USD",
        "note": src.get("note"),
    }


def _jwt_expired(token: str) -> bool:
    parts = token.split(".")
    if len(parts) != 3:
        return False
    try:
        pad = "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode("utf-8"))
        exp = payload.get("exp")
        return isinstance(exp, (int, float)) and float(exp) <= time.time() + 30.0
    except Exception:
        return False


def _discover_opencode_url() -> str | None:
    env_url = os.environ.get("PIXELNOC_OPENCODE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    try:
        out = subprocess.run(["ss", "-tlnp"], capture_output=True, text=True, timeout=2).stdout
        for line in out.splitlines():
            if "opencode-cli" not in line:
                continue
            m = re.search(r"127\.0\.0\.1:(\d+)", line)
            if m:
                return f"http://127.0.0.1:{m.group(1)}"
    except Exception:
        pass
    return None


def _fetch_opencode_limits() -> dict[str, Any] | None:
    """Fetch live OpenCode Go rolling/weekly/monthly limits from OpenCode Desktop."""
    url = _discover_opencode_url()
    if not url or not OPENCODE_SERVICE_JSON.is_file():
        return None
    try:
        svc = json.loads(OPENCODE_SERVICE_JSON.read_text(encoding="utf-8"))
        pw = svc.get("password")
        if not isinstance(pw, str) or not pw:
            return None
        auth = base64.b64encode(f"opencode:{pw}".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            f"{url}/api/experimental/usage/limits",
            headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        data = payload.get("data") if isinstance(payload, dict) else None
        go = data.get("go") if isinstance(data, dict) else None
        if not isinstance(go, dict):
            return None
        rolling = go.get("rolling") if isinstance(go.get("rolling"), dict) else {}
        weekly = go.get("weekly") if isinstance(go.get("weekly"), dict) else {}
        monthly = go.get("monthly") if isinstance(go.get("monthly"), dict) else {}
        return {
            "rolling_pct": _number(rolling.get("percent")),
            "rolling_resets_at": _to_sec(rolling.get("resetsAt")),
            "rolling_limited": bool(rolling.get("limited")),
            "weekly_pct": _number(weekly.get("percent")),
            "weekly_resets_at": _to_sec(weekly.get("resetsAt")),
            "weekly_limited": bool(weekly.get("limited")),
            "monthly_pct": _number(monthly.get("percent")),
            "monthly_resets_at": _to_sec(monthly.get("resetsAt")),
            "monthly_limited": bool(monthly.get("limited")),
        }
    except Exception:
        return None


def _query_opencode_db(now: float) -> dict[str, dict[str, Any]]:
    """Read 5h, 7d, and daily active tokens/turns per provider from OpenCode's SQLite DB."""
    if not OPENCODE_DB_PATH.is_file():
        return {}
    out: dict[str, dict[str, Any]] = {}
    cutoff_5h = int((now - 5 * 3600) * 1000)
    cutoff_7d = int((now - 7 * 86400) * 1000)
    try:
        conn = sqlite3.connect(f"file:{OPENCODE_DB_PATH}?mode=ro", uri=True, timeout=2.0)
        try:
            cur = conn.cursor()
            sql_win = """
                SELECT
                    json_extract(data, '$.model.providerID') AS prov,
                    COUNT(*) AS turns,
                    SUM(
                        COALESCE(json_extract(data, '$.tokens.input'), 0) +
                        COALESCE(json_extract(data, '$.tokens.output'), 0) +
                        COALESCE(json_extract(data, '$.tokens.cache.write'), 0)
                    ) AS active_tok
                FROM session_message
                WHERE type = 'assistant' AND time_created >= ?
                GROUP BY prov
            """
            for key, cutoff in (("5h", cutoff_5h), ("7d", cutoff_7d)):
                for prov, turns, tok in cur.execute(sql_win, (cutoff,)):
                    pid = OPENCODE_DB_MAP.get(str(prov or ""))
                    if not pid:
                        continue
                    rec = out.setdefault(pid, {"5h": {"tokens": 0, "requests": 0},
                                               "7d": {"tokens": 0, "requests": 0},
                                               "daily": {}})
                    rec[key]["tokens"] += int(tok or 0)
                    rec[key]["requests"] += int(turns or 0)

            sql_daily = """
                SELECT
                    json_extract(data, '$.model.providerID') AS prov,
                    strftime('%Y-%m-%d', time_created / 1000, 'unixepoch', 'localtime') AS day,
                    COUNT(*) AS turns,
                    SUM(
                        COALESCE(json_extract(data, '$.tokens.input'), 0) +
                        COALESCE(json_extract(data, '$.tokens.output'), 0) +
                        COALESCE(json_extract(data, '$.tokens.cache.write'), 0)
                    ) AS active_tok
                FROM session_message
                WHERE type = 'assistant' AND time_created >= ?
                GROUP BY prov, day
            """
            for prov, day, turns, tok in cur.execute(sql_daily, (cutoff_7d,)):
                pid = OPENCODE_DB_MAP.get(str(prov or ""))
                if not pid or not day:
                    continue
                rec = out.setdefault(pid, {"5h": {"tokens": 0, "requests": 0},
                                           "7d": {"tokens": 0, "requests": 0},
                                           "daily": {}})
                d = rec["daily"].setdefault(str(day), {"tokens": 0, "requests": 0})
                d["tokens"] += int(tok or 0)
                d["requests"] += int(turns or 0)
        finally:
            conn.close()
    except Exception:
        return {}
    return out


def _fetch_openai_live() -> dict[str, Any] | None:
    """Fetch live ChatGPT/Codex 5h & 7d quota via ~/.codex/auth.json."""
    if not CODEX_AUTH_JSON.is_file():
        return None
    try:
        auth = json.loads(CODEX_AUTH_JSON.read_text(encoding="utf-8"))
        tokens = auth.get("tokens") if isinstance(auth, dict) else None
        access = tokens.get("access_token") if isinstance(tokens, dict) else None
        if not isinstance(access, str) or not access or _jwt_expired(access):
            return None
        headers = {
            "Authorization": f"Bearer {access}",
            "Accept": "application/json",
            "User-Agent": "codex-cli/0.180.0",
        }
        acct = tokens.get("account_id")
        if isinstance(acct, str) and acct:
            headers["ChatGPT-Account-Id"] = acct
        req = urllib.request.Request(OPENAI_USAGE_URL, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        rate = payload.get("rate_limit") if isinstance(payload, dict) else None
        if not isinstance(rate, dict):
            return None
        primary = rate.get("primary_window") if isinstance(rate.get("primary_window"), dict) else {}
        secondary = rate.get("secondary_window") if isinstance(rate.get("secondary_window"), dict) else {}
        return {
            "plan_type": payload.get("plan_type"),
            "five_hour_pct": _number(primary.get("used_percent")),
            "five_hour_resets_at": _to_sec(primary.get("reset_at")),
            "seven_day_pct": _number(secondary.get("used_percent")),
            "seven_day_resets_at": _to_sec(secondary.get("reset_at")),
            "limited": bool(rate.get("limit_reached") or rate.get("allowed") is False),
        }
    except Exception:
        return None


def _read_claude_live(now: float) -> dict[str, Any] | None:
    """Read live Claude 5h/7d quota from claude-screen cache when fresh."""
    if not CLAUDE_LIVE_JSON.is_file():
        return None
    try:
        live = json.loads(CLAUDE_LIVE_JSON.read_text(encoding="utf-8"))
        updated = _to_sec(live.get("updated_at")) or 0.0
        age = now - updated
        if age > 12 * 3600:
            return None
        fh = live.get("five_hour") if isinstance(live.get("five_hour"), dict) else None
        sd = live.get("seven_day") if isinstance(live.get("seven_day"), dict) else None
        out: dict[str, Any] = {}
        if fh and _number(fh.get("used_percentage")) is not None:
            rst = _to_sec(fh.get("resets_at"))
            fresh = (rst is not None and rst > now - 30.0) or (rst is None and age < 1800.0)
            if fresh:
                out["five_hour_pct"] = _number(fh.get("used_percentage"))
                out["five_hour_resets_at"] = rst
        if sd and _number(sd.get("used_percentage")) is not None:
            sd_rst = _to_sec(sd.get("resets_at"))
            if sd_rst is None or sd_rst > now - 60.0:
                out["seven_day_pct"] = _number(sd.get("used_percentage"))
                out["seven_day_resets_at"] = sd_rst
        return out or None
    except Exception:
        return None


def _default_day_dates(now: float, days: int = 7) -> list[str]:
    today = dt.datetime.fromtimestamp(now).date()
    return [(today - dt.timedelta(days=days - 1 - i)).isoformat() for i in range(days)]


def normalize_ai_usage(report: dict[str, Any], nav: dict[str, Any] | None = None,
                       fetched: float | None = None,
                       opencode_limits: dict[str, Any] | None = None,
                       opencode_db: dict[str, dict[str, Any]] | None = None,
                       openai_live: dict[str, Any] | None = None,
                       claude_live: dict[str, Any] | None = None) -> dict[str, Any]:
    """Flatten ai-usage + OpenCode Desktop + live quota feeds into one UI-friendly payload."""
    now = time.time() if fetched is None else fetched
    report_providers = report.get("providers") if isinstance(report.get("providers"), dict) else {}
    nav_providers = (nav or {}).get("providers") if isinstance((nav or {}).get("providers"), dict) else {}
    oc_db = opencode_db or {}
    day_dates = report.get("day_dates") or _default_day_dates(now, 7)

    out: dict[str, Any] = {
        "ok": True,
        "fetched": now,
        "generated_at": report.get("generated_at") or dt.datetime.fromtimestamp(now).astimezone().isoformat(),
        "window_hours": report.get("window_hours", 5.0),
        "week_days": report.get("week_days", 7),
        "day_dates": day_dates,
        "recommendation": (nav or {}).get("recommendation"),
        "opencode_live": bool(opencode_limits),
        "providers": {},
        "error": None,
    }

    for pid in PROVIDER_ORDER:
        src = report_providers.get(pid) if isinstance(report_providers.get(pid), dict) else {}
        nsrc = nav_providers.get(pid) if isinstance(nav_providers.get(pid), dict) else {}
        w5 = _window(src.get("window_5h"))
        wk = _window(src.get("window_week"))

        # Merge OpenCode DB active tokens/turns for this provider
        oc = oc_db.get(pid)
        if oc:
            w5["tokens"] += int(oc["5h"]["tokens"])
            w5["requests"] += int(oc["5h"]["requests"])
            wk["tokens"] += int(oc["7d"]["tokens"])
            wk["requests"] += int(oc["7d"]["requests"])

        daily_raw = src.get("daily") if isinstance(src.get("daily"), list) else []
        daily_by_date: dict[str, dict[str, Any]] = {}
        for d in daily_raw:
            if isinstance(d, dict) and d.get("date"):
                ds = str(d["date"])
                daily_by_date[ds] = {
                    "date": ds,
                    "tokens": int(d.get("tokens") or 0),
                    "cost_usd": float(d.get("cost_usd") or 0.0),
                    "requests": int(d.get("requests") or 0),
                }
        for ds in day_dates:
            daily_by_date.setdefault(str(ds), {"date": str(ds), "tokens": 0, "cost_usd": 0.0, "requests": 0})
        if oc and isinstance(oc.get("daily"), dict):
            for ds, vals in oc["daily"].items():
                if ds in daily_by_date:
                    daily_by_date[ds]["tokens"] += int(vals.get("tokens") or 0)
                    daily_by_date[ds]["requests"] += int(vals.get("requests") or 0)
        daily = [daily_by_date[str(ds)] for ds in day_dates]
        pulse = [int(x or 0) for x in (src.get("pulse_5h") or []) if isinstance(x, (int, float))]

        capacity = nsrc.get("capacity_tokens")
        capacity_tokens = int(capacity) if isinstance(capacity, (int, float)) and not isinstance(capacity, bool) else None
        capacity_source = nsrc.get("capacity_source")
        official_pct = _number(nsrc.get("official_used_pct"))
        used_ratio = _number(nsrc.get("used_ratio"))

        # Official limits (start from ai-usage snapshot, override with live endpoints below)
        official_limits = src.get("official_limits") if isinstance(src.get("official_limits"), dict) else None
        official_5h_pct = official_7d_pct = official_30d_pct = None
        official_5h_resets = official_7d_resets = official_30d_resets = None
        official_observed_at = None
        plan_type = None
        official_fresh = False
        limited = False

        if official_limits:
            fh = official_limits.get("five_hour") if isinstance(official_limits.get("five_hour"), dict) else {}
            wk_lim = official_limits.get("week") if isinstance(official_limits.get("week"), dict) else {}
            official_5h_pct = _number(fh.get("used_percent"))
            official_7d_pct = _number(wk_lim.get("used_percent"))
            official_5h_resets = _to_sec(fh.get("resets_at"))
            official_7d_resets = _to_sec(wk_lim.get("resets_at"))
            official_observed_at = official_limits.get("observed_at")
            plan_type = official_limits.get("plan_type")
            official_fresh = bool(official_5h_resets is not None and official_5h_resets > now)

        # Provider-specific live quota overrides
        if pid == "opencode" and opencode_limits:
            plan_type = "go"
            official_5h_pct = opencode_limits.get("rolling_pct")
            official_5h_resets = opencode_limits.get("rolling_resets_at")
            official_7d_pct = opencode_limits.get("weekly_pct")
            official_7d_resets = opencode_limits.get("weekly_resets_at")
            official_30d_pct = opencode_limits.get("monthly_pct")
            official_30d_resets = opencode_limits.get("monthly_resets_at")
            limited = bool(
                opencode_limits.get("rolling_limited")
                or opencode_limits.get("weekly_limited")
                or opencode_limits.get("monthly_limited")
            )
            official_fresh = official_5h_pct is not None
            if official_5h_pct is not None:
                official_pct = official_5h_pct
                used_ratio = max(0.0, min(1.0, official_5h_pct / 100.0))

        elif pid == "openai" and openai_live:
            plan_type = openai_live.get("plan_type") or plan_type
            if openai_live.get("five_hour_pct") is not None:
                official_5h_pct = openai_live["five_hour_pct"]
                official_5h_resets = openai_live.get("five_hour_resets_at")
                official_pct = official_5h_pct
                official_fresh = True
                used_ratio = max(0.0, min(1.0, official_5h_pct / 100.0))
            if openai_live.get("seven_day_pct") is not None:
                official_7d_pct = openai_live["seven_day_pct"]
                official_7d_resets = openai_live.get("seven_day_resets_at")
            limited = bool(openai_live.get("limited"))

        elif pid == "claude":
            if claude_live:
                if claude_live.get("five_hour_pct") is not None:
                    official_5h_pct = claude_live["five_hour_pct"]
                    official_5h_resets = claude_live.get("five_hour_resets_at")
                    official_pct = official_5h_pct
                    official_fresh = True
                    used_ratio = max(0.0, min(1.0, official_5h_pct / 100.0))
                if claude_live.get("seven_day_pct") is not None:
                    official_7d_pct = claude_live["seven_day_pct"]
                    official_7d_resets = claude_live.get("seven_day_resets_at")
            if used_ratio is None:
                capacity_tokens = capacity_tokens or DEFAULT_CLAUDE_BUDGET
                capacity_source = capacity_source or "5h-budget"
                used_ratio = max(0.0, min(1.0, w5["tokens"] / max(1, capacity_tokens)))

        elif pid == "antigravity":
            plan_type = plan_type or "ultra"
            # Prefer sub-tracker's 2M 5h budget over observed-peak so bar stays meaningful
            if capacity_source in (None, "observed-peak"):
                capacity_tokens = DEFAULT_GEMINI_BUDGET
                capacity_source = "5h-budget"
            used_ratio = max(0.0, min(1.0, w5["tokens"] / max(1, capacity_tokens or DEFAULT_GEMINI_BUDGET)))

        if used_ratio is None:
            if official_pct is not None:
                used_ratio = max(0.0, min(1.0, official_pct / 100.0))
            elif official_fresh and official_5h_pct is not None:
                used_ratio = max(0.0, min(1.0, official_5h_pct / 100.0))
            elif capacity_tokens and capacity_tokens > 0:
                used_ratio = max(0.0, min(1.0, w5["tokens"] / capacity_tokens))

        entry: dict[str, Any] = {
            "id": pid,
            **PROVIDER_META[pid],
            "window_5h": w5,
            "window_7d": wk,
            "pulse_5h": pulse,
            "daily": daily,
            "capacity_tokens": capacity_tokens,
            "capacity_source": capacity_source,
            "used_ratio": used_ratio,
            "official_used_pct": official_pct,
            "official_resets_at": official_5h_resets or nsrc.get("official_resets_at"),
            "headroom_tokens": nsrc.get("headroom_tokens"),
            "burn_tokens_per_min": _number(nsrc.get("burn_tokens_per_min")),
            "idle_minutes": _number(nsrc.get("idle_minutes")),
            "remaining_turns": nsrc.get("remaining_turns"),
            "fills_at": nsrc.get("fills_at"),
            "half_free_at": nsrc.get("half_free_at"),
            "official_limits": official_limits,
            "official_5h_used_pct": official_5h_pct,
            "official_7d_used_pct": official_7d_pct,
            "official_30d_used_pct": official_30d_pct,
            "official_5h_resets_at": official_5h_resets,
            "official_7d_resets_at": official_7d_resets,
            "official_30d_resets_at": official_30d_resets,
            "official_observed_at": official_observed_at,
            "official_fresh": official_fresh,
            "limited": limited,
            "plan_type": plan_type,
        }
        if pid == "deepseek":
            entry["balance"] = _balance(report.get("deepseek_balance"))
        out["providers"][pid] = entry

    return out


def collect_ai_usage(cmd: str | None = None, timeout: float = AI_USAGE_TIMEOUT) -> dict[str, Any]:
    """Collect unified plan usage from ai-usage + OpenCode Desktop + live quotas; never raises."""
    now = time.time()
    exe = os.path.expanduser(cmd or os.environ.get("PIXELNOC_AI_USAGE_CMD") or DEFAULT_AI_USAGE_CMD)

    report: dict[str, Any] = {}
    nav: dict[str, Any] = {}
    ai_err: str | None = None
    if os.path.isfile(exe):
        try:
            report = _run_json(exe, ["--json"], timeout)
            try:
                nav = _run_json(exe, ["--nav", "--json"], timeout)
            except Exception:
                nav = {}
        except Exception as exc:
            ai_err = f"{type(exc).__name__}: {exc}"
    else:
        ai_err = f"ai-usage not found: {exe}"

    opencode_limits = _fetch_opencode_limits()
    opencode_db = _query_opencode_db(now)
    openai_live = _fetch_openai_live()
    claude_live = _read_claude_live(now)

    if not report and not opencode_limits and not opencode_db and not openai_live and not claude_live:
        return {
            "ok": False, "fetched": now, "generated_at": None,
            "window_hours": 5.0, "week_days": 7, "day_dates": [],
            "recommendation": None, "opencode_live": False, "providers": {},
            "error": ai_err or "no usage sources available",
        }

    out = normalize_ai_usage(
        report, nav, now,
        opencode_limits=opencode_limits,
        opencode_db=opencode_db,
        openai_live=openai_live,
        claude_live=claude_live,
    )
    if ai_err:
        out["error"] = ai_err
    return out
