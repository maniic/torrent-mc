"""One local web server on 127.0.0.1 for three things:

- the debug overlay (open it in a browser beside the game, or as an OBS browser source);
- the overlay's buttons, which are the same controls as the hotkeys;
- Stage 2: the Fabric mod posts live state to /mod/state and its keybinds to /mod/input.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from aiohttp import web

OVERLAY = Path(__file__).with_name("overlay.html")


def make_app(controller) -> web.Application:
    app = web.Application()

    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(OVERLAY)

    async def events(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
        await response.prepare(request)
        queue: asyncio.Queue = asyncio.Queue()
        controller.subscribers.append(queue)
        await controller.push_progress(force=True)
        await controller.apply_availability()
        try:
            while True:
                line = await queue.get()
                await response.write(f"data: {line}\n\n".encode())
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            controller.subscribers.remove(queue)
        return response

    async def control(request: web.Request) -> web.Response:
        body = await request.json()
        await controller.control(str(body.get("action", "")))
        return web.json_response({"ok": True})

    async def mod_state(request: web.Request) -> web.Response:
        await controller.on_live_state(await request.json())
        return web.json_response({"ok": True, "save_id": controller.snapshot.save_id})

    async def mod_input(request: web.Request) -> web.Response:
        body = await request.json()  # {"action": "ptt_down" | "ptt_up" | "hands_free" | "mute"}
        await controller.control(str(body.get("action", "")))
        return web.json_response({"ok": True})

    async def status(_request: web.Request) -> web.Response:
        return web.json_response(
            {"save_id": controller.snapshot.save_id, "mic_open": controller.mic_open(), "blocked": controller.blocked_reason()},
            dumps=lambda o: json.dumps(o, default=str),
        )

    app.router.add_get("/", index)
    app.router.add_get("/events", events)
    app.router.add_post("/control", control)
    app.router.add_post("/mod/state", mod_state)
    app.router.add_post("/mod/input", mod_input)
    app.router.add_get("/status", status)
    return app


async def serve(controller, port: int) -> web.AppRunner:
    runner = web.AppRunner(make_app(controller), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner
