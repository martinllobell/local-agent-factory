"""Test helpers the factory gives every project.

Repl drives an interactive program the way a person does: it sends one line and
waits for the answer before sending the next. A program that reads all of its
input before answering fails these tests, even if its final output is right.

    import sys
    from factory_testkit import Repl

    def test_answers_each_command_before_the_next():
        with Repl([sys.executable, "-m", "mypkg"]) as r:
            r.read_until("mypkg> ")
            out = r.ask("hello", "mypkg> ")
            assert "hi" in out
"""
from __future__ import annotations

import os
import select
import subprocess
import time


class Repl:
    def __init__(self, argv: list[str], cwd: str | None = None, timeout: float = 5.0,
                 env: dict[str, str] | None = None) -> None:
        self.timeout = timeout
        self._buf = b""
        self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)

    def read_until(self, text: str, timeout: float | None = None) -> str:
        """Wait until `text` shows up in the output. Return everything up to it and consume it."""
        target = text.encode()
        deadline = time.monotonic() + (timeout if timeout is not None else self.timeout)
        assert self.proc.stdout is not None
        while target not in self._buf:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssertionError(
                    f"waited {self.timeout}s for {text!r} without seeing it. Output so far: "
                    f"{self._buf.decode(errors='replace')!r}. An interactive program must answer each "
                    "line as it arrives, not after reading all of its input.")
            ready, _, _ = select.select([self.proc.stdout], [], [], left)
            if ready:
                chunk = os.read(self.proc.stdout.fileno(), 4096)
                if not chunk:
                    raise AssertionError(
                        f"the program exited while waiting for {text!r}. Output: {self._buf.decode(errors='replace')!r}")
                self._buf += chunk
        end = self._buf.index(target) + len(target)
        out, self._buf = self._buf[:end], self._buf[end:]
        return out.decode(errors="replace")

    def send(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((line + "\n").encode())
        self.proc.stdin.flush()

    def ask(self, line: str, prompt: str, timeout: float | None = None) -> str:
        """Send one line and return the answer printed before the next prompt (prompt excluded)."""
        self.send(line)
        return self.read_until(prompt, timeout)[: -len(prompt)]

    def close(self, timeout: float = 5.0) -> int:
        """Close the input (like Ctrl+D) and return the exit code."""
        if self.proc.stdin and not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise AssertionError(f"the program didn't exit within {timeout}s after its input was closed")

    def __enter__(self) -> "Repl":
        return self

    def __exit__(self, *exc: object) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
