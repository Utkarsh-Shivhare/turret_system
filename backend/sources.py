"""Open one capture per distinct source. usb, file, and rtsp all use VideoCapture."""
import sys
import threading
import time
import cv2

_pool = {}
_active = {}
_lock = threading.Lock()
RETRY_SEC = 30


class _Grabber:
    def __init__(self, kind, source):
        self.kind, self.source = kind, str(source)
        self.frame = None
        self.error = None
        self._running = True
        threading.Thread(target=self._loop, name=f"cap-{kind}", daemon=True).start()

    def _open(self):
        if self.kind == "usb":
            # Mac cameras are AVFoundation indexes. Jetson and other Linux boards are V4L2.
            backend = cv2.CAP_AVFOUNDATION if sys.platform == "darwin" else cv2.CAP_V4L2
            cap = cv2.VideoCapture(int(self.source), backend)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        elif self.kind == "rtsp":
            cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
        else:
            cap = cv2.VideoCapture(self.source)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _wait(self, seconds):
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.2)

    def _connect(self):
        deadline = time.monotonic() + 8
        cap = self._open()
        while self._running and not cap.isOpened() and time.monotonic() < deadline:
            self.error = f"waiting for {self.kind}:{self.source}"
            time.sleep(0.5)
            cap.release()
            cap = self._open()
        if cap.isOpened():
            return cap
        cap.release()
        self.error = f"cannot open {self.kind}:{self.source}, retry in {RETRY_SEC}s"
        return None

    def _read(self, cap):
        period = 0.0
        if self.kind == "file":
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            period = 1.0 / fps if fps > 1 else 0.04
        nxt = time.monotonic()
        misses = 0
        warmup = time.monotonic() + 3
        while self._running:
            ok, frame = cap.read()
            if ok and frame is not None:
                if self.kind == "usb" and time.monotonic() < warmup and float(frame.mean()) < 2.0:
                    continue
                misses = 0
                self.frame, self.error = frame, None
                if period:
                    nxt += period
                    wait = nxt - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                    else:
                        nxt = time.monotonic()
                continue
            if self.kind == "file":
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                nxt = time.monotonic()
                continue
            misses += 1
            if misses < 8:
                time.sleep(0.15)
                continue
            self.frame = None
            self.error = f"disconnected {self.kind}:{self.source}, retry in {RETRY_SEC}s"
            return

    def _loop(self):
        while self._running:
            cap = self._connect()
            if cap is None:
                if self.kind == "file" or not self._running:
                    return
                self._wait(RETRY_SEC)
                continue
            self._read(cap)
            cap.release()
            if self.kind == "file" or not self._running:
                return
            self._wait(RETRY_SEC)


def use(station, kind, source):
    key = (kind, str(source))
    with _lock:
        if key not in _pool:
            _pool[key] = _Grabber(kind, source)
        _active[station] = _pool[key]


def read(station):
    g = _active.get(station)
    frame = None if g is None else g.frame
    return None if frame is None else frame.copy()


def error(station):
    g = _active.get(station)
    return None if g is None else g.error
