"""Local artifact integrity, single-writer protection and measured process resources."""

from __future__ import annotations

import json
import math
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import psutil

from pipelines.download import digest


def write_json(path, value):
    def safe(x):
        if isinstance(x, dict):
            return {str(k): safe(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [safe(v) for v in x]
        return None if isinstance(x, float) and not math.isfinite(x) else x

    path.write_text(
        json.dumps(safe(value), indent=2, default=str, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def verify_artifacts(root):
    root = Path(root).resolve()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for name, sha in manifest["artifact_sha256"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or digest(path) != sha:
            raise ValueError(f"Artifact integrity check failed: {name}")
    return manifest


def complete(root, identity, names):
    write_json(
        root / "manifest.json",
        {
            "identity": identity,
            "artifact_sha256": {str(n): digest(root / n) for n in sorted(names)},
        },
    )


@contextmanager
def writer(root):
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".writer.lock"
    try:
        stream = lock.open("x", encoding="utf-8")
    except FileExistsError:
        raise ValueError(f"Another writer or interrupted run owns {lock}") from None
    try:
        with stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        lock.unlink(missing_ok=True)


class Resources:
    """Sample this process's RSS, including native libraries; exclude child processes."""

    def __enter__(self):
        self.started = time.perf_counter()
        self.stop = threading.Event()
        self.process = psutil.Process()
        self.peak = self.process.memory_info().rss

        def sample():
            while not self.stop.wait(0.1):
                self.peak = max(self.peak, self.process.memory_info().rss)

        self.thread = threading.Thread(target=sample, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.peak = max(self.peak, self.process.memory_info().rss)
        self.stop.set()
        self.thread.join()
        self.result = {
            "seconds": time.perf_counter() - self.started,
            "sampled_peak_process_rss_mb": self.peak / 1024**2,
            "memory_sampling_seconds": 0.1,
        }
