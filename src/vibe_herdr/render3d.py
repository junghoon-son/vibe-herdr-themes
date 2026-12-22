"""High-resolution three.js background renderer driven through a headless Chromium browser.

The bundled page in `art/` renders one palette-driven 3D scene on the GPU and POSTs the
encoded image back to a throwaway localhost server, so nothing leaves the machine.
"""

from __future__ import annotations

import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ART_DIR = Path(__file__).parent / "art"
THREE_VERSION = "r170"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
}

_MAC_BROWSERS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",
    "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
)
_PATH_BROWSERS = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
    "brave-browser",
    "chrome",
)
_WIN_BROWSERS = (
    r"Google\Chrome\Application\chrome.exe",
    r"Microsoft\Edge\Application\msedge.exe",
    r"BraveSoftware\Brave-Browser\Application\brave.exe",
)

# One browser at a time: renders are short and GPU-bound, and scrolling queues many of them.
_RENDER_LOCK = threading.Lock()


class RenderError(RuntimeError):
    """The browser could not produce an image."""


class RenderCancelled(RenderError):
    """The render was superseded before it finished."""


def find_browser() -> str | None:
    """Locate a Chromium-family browser (override with `VIBE_HERDR_BROWSER`)."""
    override = os.environ.get("VIBE_HERDR_BROWSER")
    if override:
        resolved = shutil.which(override) or override
        return resolved if Path(resolved).is_file() else None

    if sys.platform == "darwin":
        for base in ("", str(Path.home())):
            for candidate in _MAC_BROWSERS:
                path = Path(base + candidate)
                if path.is_file():
                    return str(path)
    if sys.platform.startswith("win"):
        for root_var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            root = os.environ.get(root_var)
            if not root:
                continue
            for candidate in _WIN_BROWSERS:
                path = Path(root) / candidate
                if path.is_file():
                    return str(path)
    for name in _PATH_BROWSERS:
        found = shutil.which(name)
        if found:
            return found
    return None


class _Job:
    def __init__(self, params: dict[str, Any]) -> None:
        self.token = secrets.token_urlsafe(12)
        self.params = json.dumps(params).encode("utf-8")
        self.done = threading.Event()
        self.image: bytes | None = None
        self.error: str | None = None


def _make_handler(job: _Job) -> type[http.server.BaseHTTPRequestHandler]:
    prefix = f"/{job.token}/"

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:  # silence request logging
            return

        def _send(self, code: int, body: bytes = b"", ctype: str = "text/plain") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if not path.startswith(prefix):
                self._send(404)
                return
            rel = path[len(prefix):] or "index.html"
            if rel == "params.json":
                self._send(200, job.params, _CONTENT_TYPES[".json"])
                return
            target = (ART_DIR / rel).resolve()
            if (
                ART_DIR.resolve() not in target.parents
                or target.suffix not in _CONTENT_TYPES
                or not target.is_file()
            ):
                self._send(404)
                return
            self._send(200, target.read_bytes(), _CONTENT_TYPES[target.suffix])

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            if path == prefix + "result" and body:
                job.image = body
            elif path == prefix + "error":
                job.error = body.decode("utf-8", errors="replace")[:2000] or "unknown page error"
            else:
                self._send(404)
                return
            self._send(200)
            job.done.set()

    return Handler


def _browser_args(browser: str, profile_dir: str, url: str) -> list[str]:
    return [
        browser,
        "--headless=new",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-domain-reliability",
        "--disable-sync",
        "--no-pings",
        "--mute-audio",
        "--hide-scrollbars",
        "--use-mock-keychain",
        "--password-store=basic",
        "--ignore-gpu-blocklist",
        "--enable-unsafe-swiftshader",
        f"--user-data-dir={profile_dir}",
        "--window-size=1280,800",
        url,
    ]


def render_job(
    params: dict[str, Any],
    *,
    timeout: float = 45.0,
    cancel: threading.Event | None = None,
    browser: str | None = None,
) -> bytes:
    """Render `params` (see `art/main.js`) and return the encoded image bytes."""
    exe = browser or find_browser()
    if not exe:
        raise RenderError("no Chromium-family browser found (set VIBE_HERDR_BROWSER)")

    while not _RENDER_LOCK.acquire(timeout=0.05):
        if cancel is not None and cancel.is_set():
            raise RenderCancelled("superseded while queued")
    try:
        if cancel is not None and cancel.is_set():
            raise RenderCancelled("superseded while queued")

        job = _Job(params)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(job))
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        profile_dir = tempfile.mkdtemp(prefix="vibe-herdr-browser-")
        proc: subprocess.Popen[bytes] | None = None
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/{job.token}/index.html"
            try:
                proc = subprocess.Popen(
                    _browser_args(exe, profile_dir, url),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                raise RenderError(f"could not start browser: {exc}") from exc

            deadline = time.monotonic() + timeout
            while not job.done.wait(0.05):
                if cancel is not None and cancel.is_set():
                    raise RenderCancelled("superseded while rendering")
                if proc.poll() is not None:
                    raise RenderError(f"browser exited early (code {proc.returncode})")
                if time.monotonic() > deadline:
                    raise RenderError(f"render timed out after {timeout:.0f}s")

            if job.image is None:
                raise RenderError(f"page error: {job.error}")
            return job.image
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            server.shutdown()
            server.server_close()
            shutil.rmtree(profile_dir, ignore_errors=True)
    finally:
        _RENDER_LOCK.release()
