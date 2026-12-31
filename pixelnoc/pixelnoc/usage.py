"""Collect AI plan usage from the local ``ai-usage`` dashboard (JSON output)."""

from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any

DEFAULT_AI_USAGE_CMD = "~/api_analyzer/ai-usage/ai-usage"
AI_USAGE_TIMEOUT = 25.0

PROVIDER_ORDER = ("claude", "antigravity", "openai", "deepseek")
PROVIDER_META: dict[str, dict[str, str]] = {
    "claude": {"name": "Claude Code", "short": "CLAUDE", "kind": "subscription", "color": "#F59E0B"},
    "antigravity": {"name": "Antigravity", "short": "ANTIG", "kind": "subscription", "color": "#38BDF8"},
    "openai": {"name": "OpenAI Codex", "short": "OPENAI", "kind": "subscription", "color": "#10A37F"},
    "deepseek": {"name": "DeepSeek API", "short": "DEEPSEEK", "kind": "api", "color": "#818CF8"},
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


def normalize_ai_usage(report: dict[str, Any], nav: dict[str, Any] | None = None,
                       fetched: float | None = None) -> dict[str, Any]:
    """Flatten the ai-usage report + navigator JSON into a small UI-friendly payload."""
    now = time.time() if fetched is None else fetched
    report_providers = report.get("providers") if isinstance(report.get("providers"), dict) else {}
    nav_providers = (nav or {}).get("providers") if isinstance((nav or {}).get("providers"), dict) else {}
    out: dict[str, Any] = {
        "ok": True,
        "fetched": now,
        "generated_at": report.get("generated_at"),
        "window_hours": report.get("window_hours", 5.0),
        "week_days": report.get("week_days", 7),
        "day_dates": report.get("day_dates") or [],
        "recommendation": (nav or {}).get("recommendation"),
        "providers": {},
        "error": None,
    }
    for pid in PROVIDER_ORDER:
        src = report_providers.get(pid) if isinstance(report_providers.get(pid), dict) else {}
        nsrc = nav_providers.get(pid) if isinstance(nav_providers.get(pid), dict) else {}
        w5 = _window(src.get("window_5h"))
        wk = _window(src.get("window_week"))
        daily_raw = src.get("daily") if isinstance(src.get("daily"), list) else []
        daily = [
            {
                "date": str(d.get("date") or ""),
                "tokens": int(d.get("tokens") or 0),
                "cost_usd": float(d.get("cost_usd") or 0.0),
                "requests": int(d.get("requests") or 0),
            }
            for d in daily_raw if isinstance(d, dict)
        ]
        if not daily and out["day_dates"]:
            daily = [{"date": str(d), "tokens": 0, "cost_usd": 0.0, "requests": 0}
                     for d in out["day_dates"]]
        pulse = [int(x or 0) for x in (src.get("pulse_5h") or []) if isinstance(x, (int, float))]

        capacity = nsrc.get("capacity_tokens")
        capacity_tokens = int(capacity) if isinstance(capacity, (int, float)) and not isinstance(capacity, bool) else None
        official_pct = _number(nsrc.get("official_used_pct"))
        used_ratio = _number(nsrc.get("used_ratio"))

        # Official OpenAI Codex rate-limit snapshot (5h + weekly used percent).
        official_limits = src.get("official_limits") if isinstance(src.get("official_limits"), dict) else None
        official_5h_pct = official_7d_pct = None
        official_5h_resets = official_7d_resets = None
        official_observed_at = None
        plan_type = None
        official_fresh = False
        if official_limits:
            fh = official_limits.get("five_hour") if isinstance(official_limits.get("five_hour"), dict) else {}
            wk_lim = official_limits.get("week") if isinstance(official_limits.get("week"), dict) else {}
            official_5h_pct = _number(fh.get("used_percent"))
            official_7d_pct = _number(wk_lim.get("used_percent"))
            official_5h_resets = _number(fh.get("resets_at"))
            official_7d_resets = _number(wk_lim.get("resets_at"))
            official_observed_at = official_limits.get("observed_at")
            plan_type = official_limits.get("plan_type")
            official_fresh = bool(official_5h_resets is not None and official_5h_resets > now)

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
            "capacity_source": nsrc.get("capacity_source"),
            "used_ratio": used_ratio,
            "official_used_pct": official_pct,
            "official_resets_at": nsrc.get("official_resets_at"),
            "headroom_tokens": nsrc.get("headroom_tokens"),
            "burn_tokens_per_min": _number(nsrc.get("burn_tokens_per_min")),
            "idle_minutes": _number(nsrc.get("idle_minutes")),
            "remaining_turns": nsrc.get("remaining_turns"),
            "fills_at": nsrc.get("fills_at"),
            "half_free_at": nsrc.get("half_free_at"),
            "official_limits": official_limits,
            "official_5h_used_pct": official_5h_pct,
            "official_7d_used_pct": official_7d_pct,
            "official_5h_resets_at": official_5h_resets,
            "official_7d_resets_at": official_7d_resets,
            "official_observed_at": official_observed_at,
            "official_fresh": official_fresh,
            "plan_type": plan_type,
        }
        if pid == "deepseek":
            entry["balance"] = _balance(report.get("deepseek_balance"))
        out["providers"][pid] = entry
    return out


def collect_ai_usage(cmd: str | None = None, timeout: float = AI_USAGE_TIMEOUT) -> dict[str, Any]:
    """Run the ai-usage CLI and return normalized plan usage; never raises."""
    now = time.time()
    exe = os.path.expanduser(cmd or os.environ.get("PIXELNOC_AI_USAGE_CMD") or DEFAULT_AI_USAGE_CMD)
    out: dict[str, Any] = {
        "ok": False, "fetched": now, "generated_at": None,
        "window_hours": 5.0, "week_days": 7, "day_dates": [],
        "recommendation": None, "providers": {}, "error": None,
    }
    if not os.path.isfile(exe):
        out["error"] = f"ai-usage not found: {exe}"
        return out
    try:
        report = _run_json(exe, ["--json"], timeout)
        nav: dict[str, Any] = {}
        try:
            nav = _run_json(exe, ["--nav", "--json"], timeout)
        except Exception:
            nav = {}
        return normalize_ai_usage(report, nav, now)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
