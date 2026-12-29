"""Reuse a prebuilt, data-only Portfolio MV REPL through LeanInteract."""

import os
from concurrent.futures import Future, wait
from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path
from threading import Lock, Thread
from time import perf_counter

from .bounds import check_time

LEAN_VERSION = "4.37.1"
VERSION = f"qreduce-mv/2 lean/{LEAN_VERSION}"


def _terminate(server):
    try:
        server.kill()
    except (OSError, ValueError):
        # A broken pipe can also fail on close. Never reuse this server.
        pass


def _bounded(call, deadline, *, launching=False):
    """Cover constructor and blocked writes too, not just REPL reads."""
    if deadline is None:
        return call()
    check_time(deadline)
    result = Future()

    def run():
        try:
            check_time(deadline)
            result.set_result(call())
        except BaseException as exc:  # noqa: BLE001 - propagate to the waiting caller
            result.set_exception(exc)

    def discard(future):
        if future.exception() is None:
            _terminate(future.result())

    Thread(target=run, daemon=True).start()
    try:
        done, _ = wait([result], timeout=max(0, deadline - perf_counter()))
        if not done:
            raise TimeoutError("LeanInteract deadline reached")
    except BaseException:
        if launching:
            # The worker owns a late constructor result, never the session.
            result.add_done_callback(discard)
        raise
    return result.result()


class LeanSession:
    """Own one lazy, serial LeanInteract session; never build or download a REPL."""

    def __init__(self, project: Path, *, lake: Path | str = "lake"):
        """Select a trusted local Lake project containing the compiled MV REPL."""
        self.project = project.resolve()
        self.lake = lake
        self._server = None
        self._lock = Lock()
        self._sequence = 0
        self.starts = 0
        self.binary_sha256: str | None = None
        self.startup_seconds = 0.0
        self.launch_seconds = 0.0
        self.handshake_seconds = 0.0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _stop(self, *, background=False):
        server, self._server = self._server, None
        if server is not None:
            if background:
                Thread(target=_terminate, args=(server,), daemon=False).start()
            else:
                _terminate(server)

    def close(self):
        """Terminate the server and discard its state."""
        with self._lock:
            self._stop()

    def _launch(self):
        binary = "repl.exe" if os.name == "nt" else "repl"
        path = self.project / ".lake" / "build" / "bin" / binary
        if not path.is_file():
            raise FileNotFoundError("Missing prebuilt Portfolio MV REPL")
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        try:
            from lean_interact import LeanREPLConfig, LeanServer
        except (ImportError, RuntimeError) as exc:
            raise OSError("LeanInteract unavailable") from exc

        class SessionServer(LeanServer):
            binary_sha256 = digest

            # run_dict also calls kill on broken pipes. A timeout can cause
            # exactly that failure while our cleanup thread is inside kill.
            def __init__(self, config):
                self._shutdown = Lock()
                super().__init__(config)

            def kill(self):
                with self._shutdown:
                    super().kill()

        try:
            config = LeanREPLConfig(
                local_repl_path=self.project, build_repl=False, lake_path=self.lake
            )
            if config.lean_version != f"v{LEAN_VERSION}":
                raise OSError(f"Expected Lean {LEAN_VERSION} for the local REPL")
            return SessionServer(config)
        except (ValueError, RuntimeError, AssertionError) as exc:
            raise OSError(f"Cannot start local LeanInteract session: {exc}") from exc

    def _exchange(self, operation, deadline, **args):
        self._sequence += 1
        request = {"op": operation, "id": self._sequence, **args}
        check_time(deadline)
        # Capture this server, not self._server: a timed-out worker must
        # never issue a request against a later session. Use one timer only.
        server = self._server
        try:
            reply = _bounded(lambda: server.run_dict(request, timeout=None), deadline)
        except (RuntimeError, AssertionError) as exc:
            raise OSError("LeanInteract session unavailable") from exc
        check_time(deadline)
        if (
            not isinstance(reply, dict)
            or type(reply.get("id")) is not int
            or reply["id"] != self._sequence
            or set(reply) != {"id", "result"}
        ):
            raise ValueError("Mismatched LeanInteract response")
        return reply["result"]

    @contextmanager
    def _connected(self, deadline):
        check_time(deadline)
        wait = -1 if deadline is None else max(0, deadline - perf_counter())
        if not self._lock.acquire(timeout=wait):
            raise TimeoutError("Lean session busy")
        try:
            check_time(deadline)
            if self._server is None:
                self.binary_sha256 = None
                started = perf_counter()
                launched = None
                try:
                    self._server = _bounded(self._launch, deadline, launching=True)
                    launched = perf_counter()
                    if self._exchange("version", deadline) != VERSION:
                        raise OSError("Incompatible Portfolio MV REPL")
                    self.binary_sha256 = getattr(self._server, "binary_sha256", None)
                finally:
                    ended = perf_counter()
                    self.startup_seconds += ended - started
                    boundary = ended if launched is None else launched
                    self.launch_seconds += boundary - started
                    self.handshake_seconds += ended - boundary
                self.starts += 1
            yield
        except TimeoutError:
            self._stop(background=True)
            raise
        except BaseException:
            self._stop()
            raise
        finally:
            self._lock.release()

    def warm_up(self, *, deadline: float) -> None:
        """Isolate the version handshake for explicit warm-session measurements."""
        with self._connected(deadline):
            check_time(deadline)

    def check(
        self,
        certificate: dict,
        *,
        deadline: float | None = None,
        reference: bool = False,
    ) -> dict:
        """Send one independent certificate; never retry a failed request."""
        with self._connected(deadline):
            operation = "reference" if reference else "check"
            response = self._exchange(operation, deadline, certificate=certificate)
            if isinstance(response, dict) and set(response) == {"error"}:
                raise ValueError(
                    f"Lean rejected certificate input: {response['error']}"
                )
            if not isinstance(response, dict) or set(response) != {
                "accepted",
                "valid",
                "version",
                "upper",
                "lower",
                "gap",
            }:
                raise ValueError("Invalid Portfolio MV response")
            if (
                type(response["valid"]) is not bool
                or type(response["accepted"]) is not bool
            ):
                raise ValueError("Expected explicit Lean verification booleans")
            if response["version"] != VERSION:
                raise OSError("Incompatible Portfolio MV REPL response")
            return response
