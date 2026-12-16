"""Browser tests for web projects: start the project's server, open its page in Chromium, check what it shows.

    import sys
    from factory_testkit.web import Server, browser

    def test_title_screen_shows_and_has_no_errors():
        with Server([sys.executable, "-m", "mygame", "serve"]) as srv, browser() as b:
            page = b.open(srv.url + "/?seed=7")
            page.wait_for_function("window.__game && window.__game.ready")
            assert page.evaluate("window.__game.screen") == "title"
            b.shot(page, "01-title")
            assert b.errors == [], b.errors

Rules the helpers enforce, so every web project is testable the same way:
- The server reads its port from the PORT environment variable and answers HTTP on 127.0.0.1.
- Pages may load only from that server: any request to another host is blocked and listed in `b.errors`
  (the sandbox has no internet; a game that needs a CDN is broken).
- JavaScript errors (uncaught exceptions and console.error) are listed in `b.errors`.
- `b.shot(page, name)` saves a screenshot in `.factory/shots/<name>.png`, where the reviewer looks at it.
- Check state through what the page exposes (for example `window.__game`), never through pixels.
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

CHROMIUM = "/opt/factory/bin/chromium"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Server:
    """Runs the project's server on a free port (passed as PORT) until it answers HTTP, and stops it after."""

    def __init__(self, argv: list[str], cwd: str | None = None, timeout: float = 15.0, path: str = "/",
                 env: dict[str, str] | None = None) -> None:
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self._argv, self._cwd, self._timeout, self._path = argv, cwd, timeout, path
        self._env = {**os.environ, **(env or {}), "PORT": str(self.port)}
        self.proc: subprocess.Popen[bytes] | None = None
        # A file, not a pipe: a server logging every request would fill a pipe nobody reads and freeze.
        self._log = tempfile.TemporaryFile()

    def output(self) -> str:
        """The server's last output (stdout and stderr), for failure messages."""
        try:
            self._log.seek(0)
            return self._log.read().decode(errors="replace")[-2000:]
        except (OSError, ValueError):
            return ""

    def __enter__(self) -> "Server":
        self.proc = subprocess.Popen(self._argv, cwd=self._cwd, env=self._env, stdin=subprocess.DEVNULL,
                                     stdout=self._log, stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(f"the server exited with code {self.proc.returncode} before answering on "
                                     f"PORT={self.port}. Its output:\n{self.output()}")
            try:
                with urllib.request.urlopen(self.url + self._path, timeout=1):
                    return self
            except urllib.error.HTTPError:
                return self  # it answers HTTP; the test decides whether the status is right
            except (urllib.error.URLError, ConnectionError, socket.timeout):
                time.sleep(0.1)
        self.__exit__(None, None, None)
        raise AssertionError(f"the server didn't answer HTTP on {self.url}{self._path} within {self._timeout:.0f} s "
                             f"(it must listen on 127.0.0.1 at the port in the PORT environment variable)")

    def __exit__(self, *exc: object) -> None:
        if self.proc is None:
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(timeout=3)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self._log.close()


def shots_dir() -> Path:
    """`.factory/shots/` of the project the tests run in (found from the current folder upward)."""
    here = Path.cwd().resolve()
    for d in (here, *here.parents):
        if (d / ".factory").is_dir():
            return d / ".factory" / "shots"
    return here / ".factory-shots"


class Browser:
    def __init__(self, pw_browser, width: int, height: int) -> None:  # type: ignore[no-untyped-def]
        self._browser = pw_browser
        self._context = pw_browser.new_context(viewport={"width": width, "height": height})
        self._context.route("**/*", self._only_local)
        self.errors: list[str] = []

    def _only_local(self, route) -> None:  # type: ignore[no-untyped-def]
        url = route.request.url
        host = urlparse(url).hostname or ""
        if url.startswith(("data:", "blob:", "about:")) or host in LOCAL_HOSTS:
            route.continue_()
        else:
            self.errors.append(f"blocked request to another host (the game must work offline): {url}")
            route.abort()

    def open(self, url: str, wait_until: str = "load"):  # type: ignore[no-untyped-def]
        page = self._context.new_page()
        page.on("pageerror", lambda e: self.errors.append(f"uncaught: {e}"))
        page.on("console", lambda m: self.errors.append(f"console.error: {m.text}") if m.type == "error" else None)
        page.goto(url, wait_until=wait_until)
        return page

    def shot(self, page, name: str) -> Path:  # type: ignore[no-untyped-def]
        d = shots_dir()
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{name}.png"
        page.screenshot(path=str(path))
        return path


@contextmanager
def browser(width: int = 1280, height: int = 720) -> Iterator[Browser]:
    """Headless Chromium with WebGL (software), through the factory's launcher."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, args=["--enable-unsafe-swiftshader"])
        try:
            yield Browser(b, width, height)
        finally:
            b.close()
