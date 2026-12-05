"""Click-to-track with the laptop colour blob detector.

A click samples the colour under the cursor, the same way laptop/tools/track.py does.
Each later frame keeps the blob nearest the last one. The box is that blob's bounding rect.
"""
import sys
import threading
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "laptop"))

from turret.detectors import ColorDetector, pick_target  # noqa: E402

PICK = "PICK"
_MISS_MAX = 8

_lock = threading.Lock()
_pending = {"gunner": None, "commander": None}
_det = {"gunner": None, "commander": None}
_prev = {"gunner": None, "commander": None}
_miss = {"gunner": 0, "commander": 0}
_box = {"gunner": None, "commander": None}


def arm(station, nx, ny):
    with _lock:
        _pending[station] = (float(nx), float(ny))
        _det[station] = None
        _prev[station] = None
        _miss[station] = 0
        _box[station] = None


def clear(station):
    with _lock:
        _pending[station] = None
        _det[station] = None
        _prev[station] = None
        _miss[station] = 0
        _box[station] = None


def waiting(station):
    with _lock:
        return _pending[station] is not None


def latest(station):
    with _lock:
        return _box[station]


def _pixel(frame, nx, ny):
    height, width = frame.shape[:2]
    return (
        min(width - 1, max(0, int(round(nx * width)))),
        min(height - 1, max(0, int(round(ny * height)))),
    )


def _at_click(dets, px, py):
    """The blob under the click. Otherwise the nearest blob, if it is close."""
    inside = [
        det for det in dets
        if abs(det.cx - px) <= det.w / 2 and abs(det.cy - py) <= det.h / 2
    ]
    if inside:
        return min(inside, key=lambda det: (det.cx - px) ** 2 + (det.cy - py) ** 2)
    if not dets:
        return None
    nearest = min(dets, key=lambda det: (det.cx - px) ** 2 + (det.cy - py) ** 2)
    if (nearest.cx - px) ** 2 + (nearest.cy - py) ** 2 <= 60 ** 2:
        return nearest
    return None


def _norm(frame, det):
    height, width = frame.shape[:2]
    return {
        "id": PICK,
        "label": "TRACK",
        "confidence": round(float(det.conf), 3),
        "x": min(1.0, max(0.0, (det.cx - det.w / 2) / width)),
        "y": min(1.0, max(0.0, (det.cy - det.h / 2) / height)),
        "w": min(1.0, max(0.0, det.w / width)),
        "h": min(1.0, max(0.0, det.h / height)),
    }


def _keep(station, frame, det):
    box = _norm(frame, det)
    with _lock:
        _prev[station] = det
        _miss[station] = 0
        _box[station] = box
    return box


def step(station, frame):
    """Sample the clicked colour once, then follow that blob. Runs on the camera thread."""
    if frame is None:
        return latest(station)
    with _lock:
        pending = _pending[station]
        detector = _det[station]
        prev = _prev[station]
        if pending is not None:
            _pending[station] = None
    if pending is not None:
        px, py = _pixel(frame, pending[0], pending[1])
        detector = ColorDetector([0, 0, 0], [1, 1, 1], min_area=150)
        detector.pick_color(frame, px, py)
        target = _at_click(detector.detect(frame), px, py)
        with _lock:
            _det[station] = detector
        if target is None:
            clear(station)
            return None
        return _keep(station, frame, target)
    if detector is None:
        return None
    target = pick_target(detector.detect(frame), prev)
    if target is None:
        with _lock:
            _miss[station] += 1
            missed = _miss[station]
        if missed > _MISS_MAX:
            clear(station)
            return None
        return latest(station)
    return _keep(station, frame, target)
