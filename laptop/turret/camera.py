"""Threaded camera capture: always hands out the newest frame with its capture timestamp."""
import threading
import time
from typing import Optional, Tuple

import cv2
import numpy as np


class ThreadedCamera:
    def __init__(self, index: int = 0, width: int = 1280, height: int = 720, fps: int = 30) -> None:
        self._cap = cv2.VideoCapture(index)
        # On macOS the first open triggers the camera-permission prompt and fails while it is up,
        # so keep retrying long enough for the user to click Allow.
        deadline = time.monotonic() + 10.0
        while not self._cap.isOpened() and time.monotonic() < deadline:
            time.sleep(1.0)
            self._cap = cv2.VideoCapture(index)
        if not self._cap.isOpened():
            raise RuntimeError(
                f"camera {index} could not be opened. macOS: System Settings > Privacy & Security > Camera, "
                "allow the app you run this from (Terminal / Claude / VS Code), restart that app, retry. "
                "Also check camera.index in config.yaml (0, 1, 2...).")
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self._cap.set(cv2.CAP_PROP_FPS, fps)
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # don't queue stale frames (ignored by some backends)
        self._lock = threading.Lock()
        self._frame: Optional[np.ndarray] = None
        self._t = 0.0
        self._id = 0
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="camera", daemon=True)
        self._thread.start()

    @property
    def size(self) -> Tuple[int, int]:
        return (int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))

    def latest(self) -> Tuple[Optional[np.ndarray], float, int]:
        """(frame, host monotonic time it was read, frame counter). Frame is None before the first one."""
        with self._lock:
            return self._frame, self._t, self._id

    def close(self) -> None:
        self._running = False
        self._thread.join(timeout=1.0)
        self._cap.release()

    def _loop(self) -> None:
        while self._running:
            ok, frame = self._cap.read()
            t = time.monotonic()
            if not ok:
                time.sleep(0.01)
                continue
            with self._lock:
                self._frame, self._t = frame, t
                self._id += 1
