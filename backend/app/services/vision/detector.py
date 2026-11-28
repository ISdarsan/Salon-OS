"""The detector behind a small interface. The real one runs in a separate process (torch stays out of the API); tests use
a fake. Detection never touches stock: it returns boxes, and everything after that is a proposal for a person."""

from __future__ import annotations

import json
import queue
import subprocess  # noqa: S404 (fixed argument list, no shell)
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

from app.core.config import Settings
from app.services.vision.counting import Detection

REPLY_TIMEOUT_S = 300.0
START_TIMEOUT_S = 180.0


class DetectorError(Exception):
    """The detector could not produce boxes for a photo. Carries a short code only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Detected:
    width: int
    height: int
    detections: list[Detection]


class Detector(Protocol):
    version: str

    def detect(self, path: Path) -> Detected: ...

    def close(self) -> None: ...


def _pump(stream: IO[str], out: queue.Queue[str | None]) -> None:
    for line in stream:
        out.put(line)
    out.put(None)  # end of output: the process is gone


class SubprocessDetector:
    """Long-lived detector process (the model loads once); one request at a time.

    A reply that does not arrive in time, a process that exits and a garbled line all end the same way: the process is
    killed, the photo fails with a short code, and the NEXT photo starts a fresh process (no stuck worker, no stale
    reply read as the answer to a different photo)."""

    def __init__(
        self,
        python: str,
        detector_dir: str,
        checkpoint: str,
        *,
        reply_timeout: float = REPLY_TIMEOUT_S,
    ) -> None:
        self.version = (
            f"torchvision-fasterrcnn:{Path(checkpoint).parent.name}/{Path(checkpoint).name}"
        )
        self._cmd = [
            python,
            str(Path(__file__).with_name("infer_server.py")),
            "--detector-dir",
            detector_dir,
            "--checkpoint",
            checkpoint,
        ]
        self._reply_timeout = reply_timeout
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._start()

    def _start(self) -> None:
        proc = subprocess.Popen(  # noqa: S603
            self._cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        assert proc.stdout is not None  # noqa: S101
        self._proc = proc
        self._lines = queue.Queue()
        threading.Thread(target=_pump, args=(proc.stdout, self._lines), daemon=True).start()
        try:
            ready = self._read(START_TIMEOUT_S)
        except DetectorError:
            self._kill()
            raise DetectorError("detector_start_failed") from None
        if not ready.get("ready"):
            self._kill()
            raise DetectorError("detector_start_failed")

    def _read(self, timeout: float) -> dict[str, object]:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            raise DetectorError("detector_timeout") from None
        if line is None:
            raise DetectorError("detector_exited")
        try:
            data = json.loads(line)
        except ValueError:
            raise DetectorError("detector_bad_reply") from None
        if not isinstance(data, dict):
            raise DetectorError("detector_bad_reply")
        return data

    def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)

    def detect(self, path: Path) -> Detected:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._kill()
                self._start()  # a previous failure killed the process: begin again
            proc = self._proc
            assert proc is not None and proc.stdin is not None  # noqa: S101
            try:
                proc.stdin.write(json.dumps({"path": str(path)}) + "\n")
                proc.stdin.flush()
                reply = self._read(self._reply_timeout)
            except (DetectorError, OSError) as error:
                self._kill()
                raise (
                    error if isinstance(error, DetectorError) else DetectorError("detector_exited")
                ) from None
        if "error" in reply:
            raise DetectorError("detector_failed")
        try:
            rows = reply["detections"]
            assert isinstance(rows, list)  # noqa: S101
            return Detected(
                int(reply["width"]),  # type: ignore[call-overload]
                int(reply["height"]),  # type: ignore[call-overload]
                [Detection(*map(float, r)) for r in rows],
            )
        except (KeyError, TypeError, ValueError, AssertionError):
            self._kill()
            raise DetectorError("detector_bad_reply") from None

    def close(self) -> None:
        with self._lock:
            self._kill()


def build_detector(settings: Settings) -> Detector | None:
    """None when vision is not configured (photos then wait in the queue; nothing is guessed)."""
    if not (settings.vision_python and settings.vision_detector_dir and settings.vision_checkpoint):
        return None
    if not Path(settings.vision_checkpoint).is_file():
        return None
    return SubprocessDetector(
        settings.vision_python, settings.vision_detector_dir, settings.vision_checkpoint
    )
