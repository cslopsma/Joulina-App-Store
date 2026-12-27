"""Start and proxy the Google Auth browser only while Joulina uses it."""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path

from aiohttp import ClientSession, WSMsgType, web

LISTEN_PORT = 8099
VNC_PORT = 8091
IDLE_SECONDS = 15 * 60
NOVNC_ROOT = Path("/usr/share/novnc")


class GoogleAuthRuntime:
    """Own the on-demand X11/Chromium stack and its idle lifecycle."""

    def __init__(self) -> None:
        self.processes: list[subprocess.Popen[bytes]] = []
        self.last_activity = 0.0
        self.idle_task: asyncio.Task[None] | None = None
        self.start_lock = asyncio.Lock()

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    async def ensure_started(self) -> None:
        self.touch()
        async with self.start_lock:
            if len(self.processes) == 5 and all(
                process.poll() is None for process in self.processes
            ):
                return
            self._stop_sync()
            env = os.environ.copy()
            env["DISPLAY"] = ":99"
            env["XDG_RUNTIME_DIR"] = "/tmp/runtime-root"
            Path(env["XDG_RUNTIME_DIR"]).mkdir(parents=True, exist_ok=True)
            Path("/data/chrome-profile").mkdir(parents=True, exist_ok=True)
            commands = [
                ["Xvfb", ":99", "-screen", "0", "1440x900x24", "-nolisten", "tcp"],
                ["fluxbox"],
                [
                    "x11vnc",
                    "-display",
                    ":99",
                    "-forever",
                    "-shared",
                    "-rfbport",
                    "5900",
                    "-nopw",
                    "-quiet",
                ],
                ["websockify", str(VNC_PORT), "localhost:5900"],
            ]
            for command in commands:
                self.processes.append(
                    subprocess.Popen(
                        command,
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                )
            await asyncio.sleep(1)
            self.processes.append(
                subprocess.Popen(
                    ["python3", "/app/auth_bridge.py"],
                    env=env,
                )
            )

    def _stop_sync(self) -> None:
        for process in reversed(self.processes):
            if process.poll() is not None:
                continue
            process.terminate()
        deadline = time.monotonic() + 6
        for process in self.processes:
            if process.poll() is None and time.monotonic() >= deadline:
                process.kill()
        self.processes.clear()

    async def stop(self) -> None:
        async with self.start_lock:
            self._stop_sync()

    async def idle_loop(self) -> None:
        while True:
            await asyncio.sleep(10)
            if not self.processes or time.monotonic() - self.last_activity <= IDLE_SECONDS:
                continue
            await self.stop()


runtime = GoogleAuthRuntime()


async def start_auth(request: web.Request) -> web.StreamResponse:
    """Start auth on demand, then serve the bundled noVNC launcher."""
    await runtime.ensure_started()
    return web.Response(
        status=200,
        content_type="text/html",
        text=(NOVNC_ROOT / "index.html").read_text(encoding="utf-8"),
    )


async def serve_novnc(request: web.Request) -> web.StreamResponse:
    """Serve noVNC assets while refreshing auth runtime idle state."""
    await runtime.ensure_started()
    relative = request.match_info.get("path", "vnc.html")
    path = (NOVNC_ROOT / relative).resolve()
    if NOVNC_ROOT.resolve() not in path.parents:
        raise web.HTTPForbidden()
    if not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path)


async def proxy_websocket(request: web.Request) -> web.StreamResponse:
    """Proxy the noVNC websocket into the on-demand websockify process."""
    await runtime.ensure_started()
    ws_server = web.WebSocketResponse()
    await ws_server.prepare(request)
    async with ClientSession() as session, session.ws_connect(
        f"ws://127.0.0.1:{VNC_PORT}/websockify",
        protocols=request.headers.getall("Sec-WebSocket-Protocol", []),
    ) as ws_client:
        async def client_to_server() -> None:
            async for message in ws_server:
                runtime.touch()
                if message.type == WSMsgType.BINARY:
                    await ws_client.send_bytes(message.data)
                elif message.type == WSMsgType.TEXT:
                    await ws_client.send_str(message.data)
                elif message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break

        async def server_to_client() -> None:
            async for message in ws_client:
                runtime.touch()
                if message.type == WSMsgType.BINARY:
                    await ws_server.send_bytes(message.data)
                elif message.type == WSMsgType.TEXT:
                    await ws_server.send_str(message.data)
                elif message.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break

        tasks = [
            asyncio.create_task(client_to_server()),
            asyncio.create_task(server_to_client()),
        ]
        done, pending = await asyncio.wait(
            tasks, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
    await ws_server.close()
    return ws_server


async def startup(app: web.Application) -> None:
    runtime.idle_task = asyncio.create_task(runtime.idle_loop())


async def cleanup(_app: web.Application) -> None:
    if runtime.idle_task:
        runtime.idle_task.cancel()
        await asyncio.gather(runtime.idle_task, return_exceptions=True)
    await runtime.stop()


def main() -> None:
    app = web.Application()
    app.router.add_get("/", start_auth)
    app.router.add_get("/websockify", proxy_websocket)
    app.router.add_get("/{path:.*}", serve_novnc)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    web.run_app(app, host="0.0.0.0", port=LISTEN_PORT)


if __name__ == "__main__":
    main()
