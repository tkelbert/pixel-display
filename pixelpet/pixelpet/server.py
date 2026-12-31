"""Pixel Pet control API + daemon runner."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import sprites
from .core import CONTROL_HOST, CONTROL_PORT, PetDaemon

log = logging.getLogger("pixelpet")

_daemon: PetDaemon | None = None


def _get_daemon() -> PetDaemon:
    global _daemon
    if _daemon is None:
        _daemon = PetDaemon()
    return _daemon


def json_endpoint(fn: Callable[[dict[str, Any]], dict[str, Any]]):
    async def handler(request: Request) -> JSONResponse:
        try:
            body: dict[str, Any] = {}
            if request.method not in ("GET", "HEAD"):
                raw = await request.body()
                if raw:
                    try:
                        body = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        return JSONResponse({"ok": False, "error": f"invalid JSON: {exc}"}, status_code=400)
                    if not isinstance(body, dict):
                        return JSONResponse({"ok": False, "error": "JSON body must be an object"}, status_code=400)
            result = fn(body)
            out: dict[str, Any] = {"ok": True}
            if isinstance(result, dict):
                out.update(result)
            return JSONResponse(out)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except Exception as exc:
            log.exception("request failed")
            return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status_code=500)

    handler.__name__ = getattr(fn, "__name__", "handler")
    return handler


def ep_status(body: dict[str, Any]) -> dict[str, Any]:
    return _get_daemon().status()


def _do_action(name: str) -> dict[str, Any]:
    d = _get_daemon()
    now = time.time()
    action = {
        "pet": d.pet.action_pet,
        "feed": d.pet.action_feed,
        "play": d.pet.action_play,
        "sleep": d.pet.action_sleep,
        "wake": d.pet.action_wake,
    }[name]
    action(now)
    d.pet.save()
    return {"status": d.status(now)}


def ep_pet(body: dict[str, Any]) -> dict[str, Any]:
    return _do_action("pet")


def ep_feed(body: dict[str, Any]) -> dict[str, Any]:
    return _do_action("feed")


def ep_play(body: dict[str, Any]) -> dict[str, Any]:
    return _do_action("play")


def ep_sleep(body: dict[str, Any]) -> dict[str, Any]:
    return _do_action("sleep")


def ep_wake(body: dict[str, Any]) -> dict[str, Any]:
    return _do_action("wake")


def ep_chase(body: dict[str, Any]) -> dict[str, Any]:
    d = _get_daemon()
    now = time.time()
    d.start_chase(body.get("seconds", 30.0))
    return {"status": d.status(now)}


def ep_chase_stop(body: dict[str, Any]) -> dict[str, Any]:
    d = _get_daemon()
    now = time.time()
    d.stop_chase()
    return {"status": d.status(now)}


def ep_event(body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("name", "")).strip().lower()
    if name not in sprites.STATE_FRAMES:
        raise ValueError(f"invalid event name: {name!r} (valid: {', '.join(sprites.STATE_FRAMES)})")
    try:
        duration = float(body.get("duration", 6))
    except (TypeError, ValueError):
        raise ValueError("duration must be a number") from None
    duration = max(0.5, min(600.0, duration))
    d = _get_daemon()
    now = time.time()
    if name in ("idle", "sleep", "work"):
        d.pet.state["event"] = None
        d.pet.state["sleeping"] = name == "sleep"
        d.pet.state["last_interaction"] = now
    else:
        d.pet.state["event"] = {"name": name, "until": now + duration}
        d.pet.state["sleeping"] = False
        d.pet.state["last_interaction"] = now
    d.pet._dirty = True
    d.pet.save()
    return {"status": d.status(now)}


def create_app() -> Starlette:
    routes = [
        Route("/status", json_endpoint(ep_status), methods=["GET"]),
        Route("/pet", json_endpoint(ep_pet), methods=["POST"]),
        Route("/feed", json_endpoint(ep_feed), methods=["POST"]),
        Route("/play", json_endpoint(ep_play), methods=["POST"]),
        Route("/sleep", json_endpoint(ep_sleep), methods=["POST"]),
        Route("/wake", json_endpoint(ep_wake), methods=["POST"]),
        Route("/event", json_endpoint(ep_event), methods=["POST"]),
        Route("/chase", json_endpoint(ep_chase), methods=["POST"]),
        Route("/chase/stop", json_endpoint(ep_chase_stop), methods=["POST"]),
    ]
    return Starlette(routes=routes)


async def _amain(host: str, port: int) -> None:
    import uvicorn

    daemon = _get_daemon()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app()
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    pet_task = asyncio.create_task(daemon.run())
    log.info("pixelpet control API on http://%s:%d", host, port)
    try:
        await server.serve()
    finally:
        daemon._stop = True
        pet_task.cancel()


def serve(host: str = CONTROL_HOST, port: int = CONTROL_PORT) -> None:
    try:
        asyncio.run(_amain(host, port))
    except KeyboardInterrupt:
        pass
