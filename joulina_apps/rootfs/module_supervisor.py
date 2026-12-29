"""Supervise verified Python runtime modules owned by installed Joulina apps."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import venv
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

COMPONENTS = Path("/config/custom_components")
APP_RUNTIME_ROOT = Path("/config/.joulina_core/apps")
RUNTIME_ROOT = Path("/data/joulina_modules")
STATUS_PATH = Path("/config/.joulina_core/modules.json")
LOG_PATH = Path("/config/.joulina_core/supervisor.log.json")
GATEWAY_TOKEN_PATH = Path("/config/.joulina_core/gateway-token")
POLL_SECONDS = 3
RESTART_DELAY_SECONDS = 10
SAFE_NAME = re.compile(r"[a-z0-9_]+")
SAFE_ENTRYPOINT = re.compile(r"[A-Za-z0-9_./-]+\.py")
SAFE_REQUIREMENT = re.compile(
    r"[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?(?:==|~=|>=|<=|>|<).+"
)
GATEWAY_HOST = "0.0.0.0"
GATEWAY_PORT = 8099
MAX_REQUEST_BYTES = 1024 * 1024
MODULE_TIMEOUT_SECONDS = 45
REMOVAL_CONFIRM_POLLS = 2
MODULE_START_LOCK = threading.Lock()


@dataclass
class RunningModule:
    """One supervised Core module process."""

    key: str
    source: Path
    fingerprint: str
    process: subprocess.Popen[bytes] | None
    python: Path
    entrypoint: Path
    spec: dict[str, Any]
    restart_at: float = 0
    last_used_at: float = field(default_factory=time.monotonic)
    error: str | None = None
    request_lock: threading.Lock = field(default_factory=threading.Lock)
    response_queue: queue.Queue[str] = field(default_factory=queue.Queue)
    response_reader: threading.Thread | None = None


def log(message: str) -> None:
    print(f"[joulina-core-modules] {message}", flush=True)
    try:
        records = json.loads(LOG_PATH.read_text(encoding="utf-8")) if LOG_PATH.is_file() else []
    except (OSError, ValueError):
        records = []
    records.append({
        "timestamp": time.time(),
        "source": "core.supervisor",
        "owner": "joulina_core",
        "level": "error" if "error" in message.lower() or "exit" in message.lower() else "info",
        "event": "supervisor",
        "message": message[:1000],
    })
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        temp = LOG_PATH.with_suffix(".tmp")
        temp.write_text(json.dumps(records[-500:]), encoding="utf-8")
        temp.replace(LOG_PATH)
    except OSError:
        pass


def safe_relative(base: Path, relative: str) -> Path:
    """Resolve a path below a module root or fail closed."""
    path = (base / relative).resolve()
    if base.resolve() not in path.parents and path != base.resolve():
        raise ValueError("unsafe module path")
    return path


def resolve_ui_asset(component_root: Path, relative: str) -> Path:
    """Resolve Core GUI or one installed add-on's UI asset."""
    component_root = component_root.resolve()
    if relative.startswith("apps/"):
        parts = relative.split("/", 2)
        if len(parts) != 3 or SAFE_NAME.fullmatch(parts[1]) is None:
            raise ValueError("invalid app UI path")
        candidates = (
            safe_relative(APP_RUNTIME_ROOT.resolve(), parts[1]),
            safe_relative(COMPONENTS.resolve(), parts[1]),
        )
        app_root = next(
            (candidate for candidate in candidates if candidate.is_dir()),
            candidates[-1],
        )
        return safe_relative((app_root / "www").resolve(), parts[2])
    root = component_root if relative.startswith("brand/") else component_root / "www"
    return safe_relative(root.resolve(), relative)


def discover() -> dict[str, tuple[Path, dict[str, Any]]]:
    """Discover modules from Core-runtime apps and legacy HA adapters."""
    found: dict[str, tuple[Path, dict[str, Any]]] = {}
    manifests = []
    for root in (COMPONENTS, APP_RUNTIME_ROOT):
        if root.is_dir():
            manifests.extend(root.glob("joulina_*/manifest.json"))
    for manifest_path in manifests:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            contract = manifest.get("joulina") or {}
            owner = str(manifest.get("domain") or "")
            if manifest_path.parent.name != owner:
                continue
            modules = contract.get("modules") or []
            if not isinstance(modules, list):
                continue
            for raw in modules:
                if not isinstance(raw, dict):
                    continue
                module_id = str(raw.get("id") or "")
                entrypoint = str(raw.get("entrypoint") or "")
                if not SAFE_NAME.fullmatch(module_id):
                    continue
                if not SAFE_ENTRYPOINT.fullmatch(entrypoint) or ".." in entrypoint.split("/"):
                    continue
                key = f"{owner}.{module_id}"
                found[key] = (manifest_path.parent, {**raw, "owner": owner})
        except (OSError, ValueError, TypeError):
            continue
    return found


def fingerprint(source: Path, spec: dict[str, Any]) -> str:
    """Hash the module source and contract so live updates trigger restarts."""
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True).encode())
    for path in sorted(source.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(str(path.relative_to(source)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def validate_requirements(path: Path) -> None:
    """Allow only pinned/indexed package requirements, never URLs or CLI flags."""
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        value = line.split("#", 1)[0].strip()
        if not value:
            continue
        if not SAFE_REQUIREMENT.fullmatch(value):
            raise ValueError(f"unsafe requirement on line {number}")


def prepare_environment(source: Path, spec: dict[str, Any]) -> tuple[Path, Path]:
    """Create a persistent module-specific venv and install release requirements."""
    runtime = RUNTIME_ROOT / spec["owner"] / spec["id"]
    runtime.mkdir(parents=True, exist_ok=True)
    venv_dir = runtime / ".venv"
    if not (venv_dir / "bin" / "python").is_file():
        venv.EnvBuilder(with_pip=True, system_site_packages=True).create(venv_dir)
    python = (venv_dir / "bin" / "python").resolve()
    requirements = spec.get("requirements")
    if requirements:
        requirement_path = safe_relative(source, str(requirements))
        if not requirement_path.is_file():
            raise ValueError("module requirements file is missing")
        validate_requirements(requirement_path)
        marker = runtime / ".requirements.sha256"
        digest = hashlib.sha256(requirement_path.read_bytes()).hexdigest()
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
    entrypoint = safe_relative(source, str(spec["entrypoint"]))
    if not entrypoint.is_file():
        raise ValueError("module entrypoint is missing")
    return python, entrypoint


def start_module(source: Path, spec: dict[str, Any], digest: str) -> RunningModule:
    """Start one module in its own venv and working directory."""
    key = f"{spec['owner']}.{spec['id']}"
    python, entrypoint = prepare_environment(source, spec)
    env = os.environ.copy()
    env.update(
        {
            "JOULINA_MODULE_ID": str(spec["id"]),
            "JOULINA_OWNER": str(spec["owner"]),
            "JOULINA_MODULE_VERSION": str(spec.get("version") or "0.0.0"),
            "JOULINA_CONFIG_DIR": str(Path("/config") / ".joulina_core"),
            "JOULINA_RUNTIME_DIR": str(RUNTIME_ROOT / spec["owner"] / spec["id"]),
            "JOULINA_DATA_DIR": str(
                Path("/config") / ".joulina_core" / "app-data" / spec["owner"]
            ),
        }
    )
    process = subprocess.Popen(
        [str(python), str(entrypoint)],
        cwd=source,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=None,
        text=True,
        bufsize=1,
    )
    log(f"started {key} pid={process.pid}")
    return RunningModule(key, source, digest, process, python, entrypoint, spec)


def stop_module(module: RunningModule) -> None:
    """Stop one module process cleanly, escalating if necessary."""
    process = module.process
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    log(f"stopped {module.key}")


def ensure_response_reader(module: RunningModule) -> None:
    """Start one stdout reader for portable timed module responses."""
    if module.response_reader and module.response_reader.is_alive():
        return
    process = module.process
    if process is None or process.stdout is None:
        raise RuntimeError("Runtime module is not running")

    def read_responses() -> None:
        for line in process.stdout:
            module.response_queue.put(line)
        module.response_queue.put("")

    module.response_reader = threading.Thread(
        target=read_responses,
        name=f"joulina-module-reader-{module.key}",
        daemon=True,
    )
    module.response_reader.start()


def retire_module(running: dict[str, RunningModule], module: RunningModule) -> bool:
    """Stop a module between requests; report False while it is still serving one."""
    if not module.request_lock.acquire(blocking=False):
        return False
    try:
        running.pop(module.key, None)
        stop_module(module)
        return True
    finally:
        module.request_lock.release()


def ensure_module_running(running: dict[str, RunningModule], key: str) -> RunningModule:
    """Return the live module process, starting it from disk when necessary."""
    with MODULE_START_LOCK:
        module = running.get(key)
        if module and module.process and module.process.poll() is None:
            return module
        discovered = discover().get(key)
        if discovered is None:
            raise RuntimeError("Runtime module is not installed")
        source, spec = discovered
        module = start_module(source, spec, fingerprint(source, spec))
        module.restart_at = time.monotonic() + RESTART_DELAY_SECONDS
        running[key] = module
        return module


def call_module(
    running: dict[str, RunningModule], owner: str, module_id: str, operation: str, payload: Any
) -> dict[str, Any]:
    """Send one JSON-RPC line to an app-owned module process."""
    key = f"{owner}.{module_id}"
    request = json.dumps({"operation": operation, "payload": payload}, ensure_ascii=False)
    for _attempt in range(3):
        module = running.get(key)
        if module is None or module.process is None or module.process.poll() is not None:
            module = ensure_module_running(running, key)
        with module.request_lock:
            process = module.process
            # An update may have replaced the process while this request waited.
            if running.get(key) is not module or process is None or process.poll() is not None:
                continue
            if process.stdin is None or process.stdout is None:
                raise RuntimeError("Runtime module is not running")
            module.last_used_at = time.monotonic()
            ensure_response_reader(module)
            try:
                process.stdin.write(request + "\n")
                process.stdin.flush()
                line = module.response_queue.get(timeout=MODULE_TIMEOUT_SECONDS)
            except OSError as err:
                raise RuntimeError("Runtime module stopped unexpectedly") from err
            except queue.Empty as err:
                # A late reply would otherwise be returned to the next caller.
                running.pop(key, None)
                stop_module(module)
                raise TimeoutError("Runtime module request timed out") from err
            if not line:
                raise RuntimeError("Runtime module closed its protocol stream")
            response = json.loads(line)
        break
    else:
        raise RuntimeError("Runtime module is restarting")
    if not isinstance(response, dict):
        raise RuntimeError("Runtime module returned an invalid response")
    if response.get("ok") is False:
        raise RuntimeError(str(response.get("error") or "Runtime module request failed"))
    return response


def ensure_gateway_token() -> str:
    """Create or reuse the private token shared with the Home Assistant adapter."""
    GATEWAY_TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    if GATEWAY_TOKEN_PATH.is_file():
        token = GATEWAY_TOKEN_PATH.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(48)
    GATEWAY_TOKEN_PATH.write_text(token, encoding="utf-8")
    GATEWAY_TOKEN_PATH.chmod(0o600)
    return token


def start_gateway(
    running: dict[str, RunningModule], errors: dict[str, str]
) -> ThreadingHTTPServer:
    """Expose generic module RPC inside the private add-on network only."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def send_ui(self, relative: str) -> None:
            component_root = Path("/bootstrap/joulina_app_store")
            try:
                target = resolve_ui_asset(component_root, relative)
            except ValueError:
                self.send_json(404, {"ok": False, "error": "not_found"})
                return
            if not target.is_file():
                self.send_json(404, {"ok": False, "error": "not_found"})
                return
            content_types = {
                ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".html": "text/html; charset=utf-8",
                ".png": "image/png",
                ".svg": "image/svg+xml",
            }
            payload = target.read_bytes()
            self.send_response(200)
            self.send_header(
                "Content-Type",
                content_types.get(target.suffix, "application/octet-stream"),
            )
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path.startswith("/ui/"):
                self.send_ui(path.removeprefix("/ui/"))
                return
            self.send_json(404, {"ok": False, "error": "not_found"})

        def send_json(self, status: int, body: dict[str, Any]) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self) -> None:
            provided_token = self.headers.get("X-Joulina-Gateway-Token", "")
            if not hmac.compare_digest(provided_token, self.server.gateway_token):
                self.send_json(403, {"ok": False, "error": "forbidden"})
                return
            path = urlparse(self.path).path.strip("/").split("/")
            if len(path) != 5 or path[:2] != ["v1", "modules"]:
                self.send_json(404, {"ok": False, "error": "not_found"})
                return
            owner, module_id, operation = path[2:]
            if any(SAFE_NAME.fullmatch(value) is None for value in (owner, module_id, operation)):
                self.send_json(400, {"ok": False, "error": "invalid_identity"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_REQUEST_BYTES:
                    raise ValueError("invalid request size")
                request = json.loads(self.rfile.read(length).decode("utf-8-sig"))
                if not isinstance(request, dict):
                    raise ValueError("request body must be an object")
                result = call_module(running, owner, module_id, operation, request)
                self.send_json(200, {"ok": True, **result})
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as err:
                self.send_json(400, {"ok": False, "error": str(err)})
            except TimeoutError as err:
                self.send_json(504, {"ok": False, "error": str(err)})
            except (OSError, RuntimeError, subprocess.SubprocessError) as err:
                status = 503 if f"{owner}.{module_id}" not in errors else 500
                self.send_json(status, {"ok": False, "error": str(err)})

    server = ThreadingHTTPServer((GATEWAY_HOST, GATEWAY_PORT), Handler)
    server.gateway_token = ensure_gateway_token()
    threading.Thread(
        target=server.serve_forever,
        name="joulina-module-gateway",
        daemon=True,
    ).start()
    log(f"module gateway listening on {GATEWAY_HOST}:{GATEWAY_PORT}")
    return server


def write_status(running: dict[str, RunningModule], errors: dict[str, str]) -> None:
    """Atomically publish module status for the Store and diagnostics."""
    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    modules = []
    for key in sorted(set(running) | set(errors)):
        module = running.get(key)
        process = module.process if module else None
        modules.append(
            {
                "key": key,
                "owner": module.spec["owner"] if module else key.partition(".")[0],
                "id": module.spec["id"] if module else key.partition(".")[2],
                "version": module.spec.get("version") if module else None,
                "description": module.spec.get("description") if module else None,
                "autostart": module.spec.get("autostart", True) if module else None,
                "idle_stop_seconds": module.spec.get("idle_stop_seconds", 0) if module else 0,
                "state": "running" if process and process.poll() is None else "error",
                "pid": process.pid if process and process.poll() is None else None,
                "error": errors.get(key) or module.error if module else errors.get(key),
            }
        )
    temp = STATUS_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps({"updated_at": time.time(), "modules": modules}), encoding="utf-8")
    temp.replace(STATUS_PATH)


def main() -> int:
    """Reconcile installed module contracts with running processes forever."""
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
    running: dict[str, RunningModule] = {}
    errors: dict[str, str] = {}
    gateway = start_gateway(running, errors)
    missing_polls: dict[str, int] = {}
    stopping = False

    def request_stop(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    while not stopping:
        discovered = discover()
        missing_polls = {
            key: missing_polls.get(key, 0) + 1 for key in set(running) - set(discovered)
        }
        for key, polls in missing_polls.items():
            # Removal deletes module state, so never act on one glance mid-install.
            if polls < REMOVAL_CONFIRM_POLLS:
                continue
            removed = running.pop(key, None)
            if removed is None:
                continue
            stop_module(removed)
            shutil.rmtree(
                RUNTIME_ROOT / removed.spec["owner"] / removed.spec["id"],
                ignore_errors=True,
            )
            errors.pop(key, None)

        for key, (source, spec) in discovered.items():
            if spec.get("autostart", True) is False:
                existing = running.get(key)
                idle_seconds = max(0, int(spec.get("idle_stop_seconds", 300)))
                try:
                    if existing and (
                        existing.fingerprint != fingerprint(source, spec)
                        or 0 < idle_seconds <= time.monotonic() - existing.last_used_at
                    ):
                        retire_module(running, existing)
                    errors.pop(key, None)
                except OSError as err:
                    log(f"{key}: {err}")
                continue
            try:
                digest = fingerprint(source, spec)
                current = running.get(key)
                if current and current.fingerprint != digest:
                    if not retire_module(running, current):
                        continue
                    current = None
                if current and current.process and current.process.poll() is None:
                    errors.pop(key, None)
                    continue
                if current and time.monotonic() < current.restart_at:
                    continue
                if current and current.process and current.process.poll() is not None:
                    code = current.process.returncode
                    errors[key] = f"module exited with code {code}; restarting"
                module = start_module(source, spec, digest)
                module.restart_at = time.monotonic() + RESTART_DELAY_SECONDS
                running[key] = module
                errors.pop(key, None)
            except Exception as err:  # noqa: BLE001 - report one module without stopping Core
                errors[key] = str(err)
                log(f"{key}: {err}")
                failed = running.get(key)
                if failed:
                    failed.restart_at = time.monotonic() + RESTART_DELAY_SECONDS
        write_status(running, errors)
        time.sleep(POLL_SECONDS)

    gateway.shutdown()
    gateway.server_close()
    for module in running.values():
        stop_module(module)
    return 0


if __name__ == "__main__":
    sys.exit(main())
