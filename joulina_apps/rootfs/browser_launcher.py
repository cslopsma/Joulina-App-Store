"""Launch app-owned browser modules through one generic Joulina Core runtime."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
import venv
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, WSMsgType, web

LISTEN_PORT = 8099
VNC_PORT = 8091
IDLE_SECONDS = 15 * 60
COMPONENTS = Path("/config/custom_components")
RUNTIME_ROOT = Path("/data/joulina_modules")
NOVNC_ROOT = Path("/usr/share/novnc")
SAFE_ID = re.compile(r"joulina_[a-z0-9_]+")
SAFE_MODULE = re.compile(r"[a-z0-9_]+")
SAFE_REQUIREMENT = re.compile(
    r"[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?(?:==|~=|>=|<=|>|<).+"
)


class BrowserRuntime:
    """Own one isolated on-demand browser and app-owned driver process."""

    def __init__(self) -> None:
        self.processes: list[subprocess.Popen[bytes]] = []
        self.module_key: str | None = None
        self.last_activity = 0.0
        self.idle_task: asyncio.Task[None] | None = None
        self.start_lock = asyncio.Lock()

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    def _module_spec(self, owner: str, module_id: str) -> tuple[Path, dict[str, Any]]:
        if not SAFE_ID.fullmatch(owner) or not SAFE_MODULE.fullmatch(module_id):
            raise ValueError("invalid browser module identity")
        component = (COMPONENTS / owner).resolve()
        manifest = json.loads(
            (component / "manifest.json").read_text(encoding="utf-8-sig")
        )
        if manifest.get("domain") != owner:
            raise ValueError("browser module owner manifest mismatch")
        modules = (manifest.get("joulina") or {}).get("modules") or []
        spec = next((item for item in modules if item.get("id") == module_id), None)
        if not isinstance(spec, dict):
            raise ValueError("browser module is not declared by the app")
        if spec.get("autostart", True) is not False:
            raise ValueError("browser module must be on-demand")
        return component, spec

    def _safe_path(self, base: Path, relative: str) -> Path:
        path = (base / relative).resolve()
        if base.resolve() not in path.parents and path != base.resolve():
            raise ValueError("unsafe module path")
        return path

    def _prepare(self, owner: str, module_id: str) -> tuple[Path, Path, Path]:
        source, spec = self._module_spec(owner, module_id)
        entrypoint = self._safe_path(source, str(spec.get("entrypoint") or ""))
        if not entrypoint.is_file():
            raise ValueError("browser module entrypoint is missing")
        runtime = RUNTIME_ROOT / owner / module_id
        runtime.mkdir(parents=True, exist_ok=True)
        venv_dir = runtime / ".venv"
        if not (venv_dir / "bin" / "python").is_file():
            venv.EnvBuilder(with_pip=True, system_site_packages=True).create(venv_dir)
        python = (venv_dir / "bin" / "python").resolve()
        requirements = spec.get("requirements")
        if requirements:
            requirement_path = self._safe_path(source, str(requirements))
            if not requirement_path.is_file():
                raise ValueError("browser module requirements are missing")
            digest = hashlib.sha256(requirement_path.read_bytes()).hexdigest()
            marker = runtime / ".requirements.sha256"
            for line in requirement_path.read_text(encoding="utf-8").splitlines():
                value = line.split("#", 1)[0].strip()
                if value and not SAFE_REQUIREMENT.fullmatch(value):
                    raise ValueError("unsafe browser module requirement")
            if not marker.is_file() or marker.read_text().strip() != digest:
                subprocess.run(
                    [
                        str(python),
                        "-m",
                        "pip",
                        "install",
                        "--disable-pip-version-check",
                        "-r",
                        str(requirement_path),
                    ],
                    check=True,
                )
                marker.write_text(digest)
        return source, python, entrypoint

    async def ensure_started(self, owner: str, module_id: str) -> None:
        self.touch()
        key = f"{owner}.{module_id}"
        async with self.start_lock:
            if self.module_key == key and self.processes and all(
                process.poll() is None for process in self.processes
            ):
                return
            self._stop_sync()
            source, python, entrypoint = self._prepare(owner, module_id)
            env = os.environ.copy()
            env.update(
                {
                    "DISPLAY": ":99",
                    "XDG_RUNTIME_DIR": "/tmp/runtime-root",
                    "JOULINA_OWNER": owner,
                    "JOULINA_MODULE_ID": module_id,
                    "JOULINA_RUNTIME_DIR": str(RUNTIME_ROOT / owner / module_id),
                }
            )
            Path(env["XDG_RUNTIME_DIR"]).mkdir(parents=True, exist_ok=True)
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
                subprocess.Popen([str(python), str(entrypoint)], cwd=source, env=env)
            )
            self.module_key = key

    def _stop_sync(self) -> None:
        for process in reversed(self.processes):
            if process.poll() is None:
                process.terminate()
        for process in self.processes:
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
        self.processes.clear()
        self.module_key = None

    async def stop(self) -> None:
        async with self.start_lock:
            self._stop_sync()

    async def idle_loop(self) -> None:
        while True:
            await asyncio.sleep(10)
            if self.processes and time.monotonic() - self.last_activity > IDLE_SECONDS:
                await self.stop()


runtime = BrowserRuntime()


def request_module(request: web.Request) -> tuple[str, str]:
    owner = str(request.query.get("owner") or "")
    module_id = str(request.query.get("module") or "")
    if not owner or not module_id:
        raise web.HTTPBadRequest(text="browser module identity is required")
    return owner, module_id


async def start_browser(request: web.Request) -> web.StreamResponse:
    owner, module_id = request_module(request)
    await runtime.ensure_started(owner, module_id)
    return web.Response(
        status=200,
        content_type="text/html",
        text=(NOVNC_ROOT / "index.html").read_text(encoding="utf-8"),
    )


async def serve_novnc(request: web.Request) -> web.StreamResponse:
    relative = request.match_info.get("path", "vnc.html")
    path = (NOVNC_ROOT / relative).resolve()
    if NOVNC_ROOT.resolve() not in path.parents:
        raise web.HTTPForbidden()
    if not path.is_file():
        raise web.HTTPNotFound()
    runtime.touch()
    return web.FileResponse(path)


async def proxy_websocket(request: web.Request) -> web.StreamResponse:
    if not runtime.processes:
        raise web.HTTPConflict(text="browser runtime is not active")
    runtime.touch()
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

        tasks = [asyncio.create_task(client_to_server()), asyncio.create_task(server_to_client())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
    await ws_server.close()
    return ws_server


async def startup(_app: web.Application) -> None:
    runtime.idle_task = asyncio.create_task(runtime.idle_loop())


async def cleanup(_app: web.Application) -> None:
    if runtime.idle_task:
        runtime.idle_task.cancel()
        await asyncio.gather(runtime.idle_task, return_exceptions=True)
    await runtime.stop()


def main() -> None:
    app = web.Application()
    app.router.add_get("/", start_browser)
    app.router.add_get("/websockify", proxy_websocket)
    app.router.add_get("/{path:.*}", serve_novnc)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    web.run_app(app, host="0.0.0.0", port=LISTEN_PORT)


if __name__ == "__main__":
    main()
