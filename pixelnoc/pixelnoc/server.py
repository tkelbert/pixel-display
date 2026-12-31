"""Desk NOC control API + daemon runner."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Callable

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .core import CONTROL_HOST, CONTROL_PORT, NocDaemon

log = logging.getLogger("pixelnoc")

_daemon: NocDaemon | None = None


def _get_daemon() -> NocDaemon:
    global _daemon
    if _daemon is None:
        _daemon = NocDaemon()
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


def ep_notify(body: dict[str, Any]) -> dict[str, Any]:
    text = body.get("text")
    if not text:
        raise ValueError("missing required field: text")
    try:
        duration = float(body.get("duration", 10.0))
    except (TypeError, ValueError):
        raise ValueError("duration must be a number") from None
    return _get_daemon().notify(str(text), duration)


def ep_pause(body: dict[str, Any]) -> dict[str, Any]:
    return _get_daemon().pause()


def ep_resume(body: dict[str, Any]) -> dict[str, Any]:
    return _get_daemon().resume()


def ep_refresh(body: dict[str, Any]) -> dict[str, Any]:
    return _get_daemon().refresh()


def ep_clear(body: dict[str, Any]) -> dict[str, Any]:
    return _get_daemon().clear_queue()


def ep_automation(body: dict[str, Any]) -> dict[str, Any]:
    return _get_daemon().set_automation(body)


def create_app() -> Starlette:
    routes = [
        Route("/status", json_endpoint(ep_status), methods=["GET"]),
        Route("/notify", json_endpoint(ep_notify), methods=["POST"]),
        Route("/pause", json_endpoint(ep_pause), methods=["POST"]),
        Route("/resume", json_endpoint(ep_resume), methods=["POST"]),
        Route("/refresh", json_endpoint(ep_refresh), methods=["POST"]),
        Route("/clear", json_endpoint(ep_clear), methods=["POST"]),
        Route("/automation", json_endpoint(ep_automation), methods=["POST"]),
    ]
    return Starlette(routes=routes)


async def _amain(host: str, port: int) -> None:
    import uvicorn

    daemon = _get_daemon()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = uvicorn.Config(create_app(), host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(daemon.run())
    log.info("pixelnoc control API on http://%s:%d", host, port)
    try:
        await server.serve()
    finally:
        task.cancel()


def serve(host: str = CONTROL_HOST, port: int = CONTROL_PORT) -> None:
    try:
        asyncio.run(_amain(host, port))
    except KeyboardInterrupt:
        pass
