"""Launch app-owned browser modules through one generic Joulina Core runtime."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import venv
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, WSMsgType, web

LISTEN_PORT = 8099
VNC_PORT = 8091
IDLE_SECONDS = 15 * 60
STARTUP_TIMEOUT_SECONDS = 90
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
        self.process_labels: dict[subprocess.Popen[bytes], str] = {}
        self.process_logs: dict[subprocess.Popen[bytes], Path] = {}
        self.module_key: str | None = None
        self.module_signature: str | None = None
        self.last_activity = 0.0
        self.state = "idle"
        self.error: str | None = None
        self.message: str | None = None
        self.splash_process: subprocess.Popen[bytes] | None = None
        self.start_task: asyncio.Task[None] | None = None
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

    def _module_signature(self, owner: str, module_id: str) -> str:
        component, spec = self._module_spec(owner, module_id)
        digest = hashlib.sha256((component / "manifest.json").read_bytes())
        entrypoint = self._safe_path(component, str(spec.get("entrypoint") or ""))
        digest.update(entrypoint.read_bytes())
        if requirements := spec.get("requirements"):
            requirement_path = self._safe_path(component, str(requirements))
            digest.update(requirement_path.read_bytes())
        return digest.hexdigest()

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
        signature = self._module_signature(owner, module_id)
        async with self.start_lock:
            if (
                self.module_key == key
                and self.module_signature == signature
                and self.processes
                and all(process.poll() is None for process in self.processes)
            ):
                return
            self._stop_sync()
            self.module_key = key
            self.module_signature = signature
            self.state = "starting"
            self.error = None
            self.message = "Beveiligde browser starten..."
            self._cleanup_temporary_runtime(owner, module_id)
            source = self._module_spec(owner, module_id)[0]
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
            display_commands = [
                ("Xvfb", ["Xvfb", ":99", "-screen", "0", "1440x900x24", "-nolisten", "tcp"], 0.5),
                ("fluxbox", ["fluxbox"], 0.25),
                (
                    "x11vnc",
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
                    0.5,
                ),
                ("websockify", ["websockify", str(VNC_PORT), "localhost:5900"], 0.25),
            ]
            for label, command, delay in display_commands:
                if not self._start_process(label, command, source, env):
                    return
                await asyncio.sleep(delay)
                if failure := self.failure_message():
                    self._stop_sync()
                    self.state = "error"
                    self.error = failure
                    return

            self._start_splash(env)
            self.state = "preparing"
            self.message = "Browser is gestart; Google-koppeling voorbereiden..."
            _, python, entrypoint = await asyncio.wait_for(
                asyncio.to_thread(self._prepare, owner, module_id),
                timeout=STARTUP_TIMEOUT_SECONDS,
            )
            self.message = "Google-aanmelding openen..."
            if not self._start_process(
                module_id, [str(python), str(entrypoint)], source, env
            ):
                return
            await asyncio.sleep(1.0)
            if failure := self.failure_message():
                self._stop_sync()
                self.state = "error"
                self.error = failure
                return
            self._stop_splash()
            self.module_key = key
            self.state = "running"
            self.message = None

    def _start_process(
        self,
        label: str,
        command: list[str],
        cwd: Path,
        env: dict[str, str],
    ) -> bool:
        log_path = Path("/tmp") / f"joulina-{label}.log"
        log_path.write_text("", encoding="utf-8")
        with log_path.open("ab") as log_file:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        self.processes.append(process)
        self.process_labels[process] = label
        self.process_logs[process] = log_path
        if process.poll() is None:
            return True
        output = log_path.read_text(encoding="utf-8", errors="replace")[-800:].strip()
        detail = f" ({output})" if output else ""
        self._stop_sync()
        self.state = "error"
        self.error = f"{label} exited with code {process.returncode}{detail}"
        return False

    def _start_splash(self, env: dict[str, str]) -> None:
        profile = Path("/tmp/joulina-browser-splash")
        shutil.rmtree(profile, ignore_errors=True)
        page = Path("/tmp/joulina-browser-start.html")
        page.write_text(
            "<meta charset='utf-8'><style>body{font:20px sans-serif;"
            "background:#111315;color:#eee;display:grid;place-items:center;"
            "margin:0}main{max-width:600px;padding:40px}p{color:#b9c0c8}</style>"
            "<main><h1>Google-koppeling voorbereiden</h1>"
            "<p>De beveiligde browser start; de laatste onderdelen worden geladen.</p>"
            "</main>",
            encoding="utf-8",
        )
        self.splash_process = subprocess.Popen(
            [
                "/usr/bin/chromium",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--no-first-run",
                "--start-maximized",
                f"--user-data-dir={profile}",
                page.as_uri(),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _stop_splash(self) -> None:
        if self.splash_process and self.splash_process.poll() is None:
            self.splash_process.terminate()
            try:
                self.splash_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.splash_process.kill()
                self.splash_process.wait(timeout=5)
        self.splash_process = None
        shutil.rmtree(Path("/tmp/joulina-browser-splash"), ignore_errors=True)

    def failure_message(self) -> str | None:
        for process in self.processes:
            if process.poll() is None:
                continue
            label = self.process_labels.get(process, "browser process")
            log_path = self.process_logs.get(process)
            output = ""
            if log_path and log_path.is_file():
                output = log_path.read_text(encoding="utf-8", errors="replace")[-800:].strip()
            detail = f" ({output})" if output else ""
            return f"{label} exited with code {process.returncode}{detail}"
        return None

    def _cleanup_temporary_runtime(self, owner: str, module_id: str) -> None:
        runtime = RUNTIME_ROOT / owner / module_id
        shutil.rmtree(runtime / "pip-cache", ignore_errors=True)
        shutil.rmtree(Path("/tmp/runtime-root"), ignore_errors=True)
        status_path = runtime / "auth-status.json"
        try:
            completed = json.loads(status_path.read_text(encoding="utf-8")).get("state") == "completed"
        except (OSError, ValueError):
            completed = False
        if completed:
            shutil.rmtree(runtime / "chrome-profile", ignore_errors=True)
            status_path.unlink(missing_ok=True)
        (runtime / "chrome-profile").mkdir(parents=True, exist_ok=True)

    def _stop_sync(self) -> None:
        self._stop_splash()
        for process in reversed(self.processes):
            if process.poll() is None:
                process.terminate()
        for process in self.processes:
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
        self.processes.clear()
        self.process_labels.clear()
        for log_path in self.process_logs.values():
            log_path.unlink(missing_ok=True)
        self.process_logs.clear()
        stopped_key = self.module_key
        self.module_key = None
        self.module_signature = None
        self.state = "idle"
        if stopped_key:
            owner, module_id = stopped_key.split(".", 1)
            runtime = RUNTIME_ROOT / owner / module_id
            try:
                completed = json.loads(
                    (runtime / "auth-status.json").read_text(encoding="utf-8")
                ).get("state") == "completed"
            except (OSError, ValueError):
                completed = False
            if completed:
                shutil.rmtree(runtime / "chrome-profile", ignore_errors=True)
        shutil.rmtree(Path("/tmp/runtime-root"), ignore_errors=True)
        for socket in (Path("/tmp/.X11-unix/X99"), Path("/tmp/.X99-lock")):
            socket.unlink(missing_ok=True)

    async def stop(self) -> None:
        async with self.start_lock:
            stopped_key = self.module_key
            self._stop_sync()
            if stopped_key:
                owner, module_id = stopped_key.split(".", 1)
                runtime = RUNTIME_ROOT / owner / module_id
                try:
                    completed = json.loads(
                        (runtime / "auth-status.json").read_text(encoding="utf-8")
                    ).get("state") == "completed"
                except (OSError, ValueError):
                    completed = False
                if completed:
                    shutil.rmtree(runtime / "chrome-profile", ignore_errors=True)
            shutil.rmtree(Path("/tmp/runtime-root"), ignore_errors=True)
            for socket in (Path("/tmp/.X11-unix/X99"), Path("/tmp/.X99-lock")):
                socket.unlink(missing_ok=True)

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
    if not runtime.start_task or runtime.start_task.done():
        runtime.start_task = asyncio.create_task(
            runtime.ensure_started(owner, module_id)
        )
        runtime.start_task.add_done_callback(_record_start_error)
    html = f"""<!doctype html><meta charset='utf-8'>
<title>Joulina Google Auth</title>
<style>
body{{font:16px sans-serif;background:#111315;color:#eee;padding:48px}}
code{{color:#7ed6df}}
</style>
<h1>Browser wordt gestart</h1><p id='status'>Klaarzetten van {owner}.{module_id}…</p>
<script>
const status = document.querySelector('#status');
async function poll() {{
  try {{
    const response = await fetch('health?owner={owner}&module={module_id}');
    const data = await response.json();
    status.textContent = data.message || data.state;
    if (data.state === 'running' || data.state === 'preparing') {{
      window.opener?.postMessage({{
        type: 'joulina-google-auth-status', state: data.state
      }}, location.origin);
      location.replace('vnc.html?autoconnect=true&resize=scale&reconnect=true&path=joulina_app_store/browser/websockify');
    }}
    if (data.state === 'error') {{
      clearInterval(timer);
      window.opener?.postMessage({{
        type: 'joulina-google-auth-status', state: 'error', message: data.message
      }}, location.origin);
      document.body.innerHTML = '<h1>Google Auth kon niet starten</h1><p>' +
        (data.message || 'Onbekende fout') +
        '</p><p>Sluit dit tabblad en controleer het Joulina Apps-logboek.</p>';
    }}
  }} catch (error) {{ status.textContent = 'Wachten op Core…'; }}
}}
const timer = setInterval(poll, 800); poll();
</script>"""
    return web.Response(status=200, content_type="text/html", text=html)


def _record_start_error(task: asyncio.Task[None]) -> None:
    try:
        task.result()
    except TimeoutError:
        runtime._stop_sync()
        runtime.state = "error"
        runtime.error = "Browser voorbereiden duurde langer dan 90 seconden"
    except Exception as err:  # noqa: BLE001
        runtime._stop_sync()
        runtime.state = "error"
        runtime.error = str(err)


async def browser_health(_request: web.Request) -> web.Response:
    if runtime.state == "running" and (failure := runtime.failure_message()):
        runtime.state = "error"
        runtime.error = failure
    logs = {}
    for process, log_path in runtime.process_logs.items():
        label = runtime.process_labels.get(process, "process")
        if log_path.is_file():
            logs[label] = log_path.read_text(
                encoding="utf-8", errors="replace"
            )[-300:]
    return web.json_response(
        {
            "state": runtime.state,
            "module": runtime.module_key,
            "message": runtime.error or runtime.message,
            "logs": logs,
        }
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
    async with ClientSession() as session:
        ws_client = None
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                ws_client = await session.ws_connect(
                    f"ws://127.0.0.1:{VNC_PORT}/",
                    protocols=request.headers.getall("Sec-WebSocket-Protocol", []),
                )
                break
            except (ConnectionError, OSError):
                await asyncio.sleep(0.2)
        if ws_client is None:
            await ws_server.close(
                code=1011, message=b"VNC runtime is still starting"
            )
            return ws_server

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
        await ws_client.close()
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
    app.router.add_get("/health", browser_health)
    app.router.add_get("/websockify", proxy_websocket)
    app.router.add_get("/{path:.*}", serve_novnc)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    web.run_app(app, host="0.0.0.0", port=LISTEN_PORT)


if __name__ == "__main__":
    main()
