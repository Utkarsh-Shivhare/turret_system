"""Hold the locked box on the live camera frames.

VitTrack follows the image patch between YOLO updates and returns a score.
A detection that overlaps the track is fused with it. A detection that misses
the track restarts the tracker on the model box. A low score drops the hold,
so the PID is given nothing until YOLO sees the object again.
"""
import threading
from pathlib import Path

import cv2

_NET = Path(__file__).with_name("models") / "object_tracking_vittrack_2023sep.onnx"
_SCORE_MIN = 0.3
_IOU_AGREE = 0.3
_W_DET = 0.65
_COAST_S = 0.45

PICK = "C1"
_PATCH = 0.10
_PICK_SCORE = 0.2
_PICK_COAST_S = 1.2

_lock = threading.Lock()
_ready = None
_slot = {name: None for name in ("gunner", "commander")}
_pick = {name: None for name in ("gunner", "commander")}


def _tracker():
    global _ready
    if _ready is False:
        return None
    if not _NET.is_file():
        _ready = False
        return None
    params = cv2.TrackerVit_Params()
    params.net = str(_NET)
    try:
        made = cv2.TrackerVit_create(params)
    except cv2.error:
        _ready = False
        return None
    _ready = True
    return made


def _empty():
    return {"tracker": None, "lock": None, "seen": None, "box": None, "lost": None}


def _get(station):
    slot = _slot.get(station)
    if slot is None:
        slot = _empty()
        _slot[station] = slot
    return slot


def clear(station):
    with _lock:
        _slot[station] = _empty()


def view(station):
    with _lock:
        box = (_slot.get(station) or {}).get("box")
        if not box:
            return None
        return {"src": box["src"], "score": box["score"]}


def _rect(frame, box):
    height, width = frame.shape[:2]
    x = min(width - 8, max(0, int(round(box["x"] * width))))
    y = min(height - 8, max(0, int(round(box["y"] * height))))
    w = min(width - x, max(8, int(round(box["w"] * width))))
    h = min(height - y, max(8, int(round(box["h"] * height))))
    return (x, y, w, h)


def _clamp(frame, rect):
    height, width = frame.shape[:2]
    x, y, w, h = rect
    x = min(width - 8, max(0, x))
    y = min(height - 8, max(0, y))
    w = min(width - x, max(8, w))
    h = min(height - y, max(8, h))
    return (int(round(x)), int(round(y)), int(round(w)), int(round(h)))


def _iou(a, b):
    ax2, ay2 = a[0] + a[2], a[1] + a[3]
    bx2, by2 = b[0] + b[2], b[1] + b[3]
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 1e-6 else 0.0


def _fuse(det, trk):
    return tuple(_W_DET * d + (1 - _W_DET) * t for d, t in zip(det, trk))


def _as_box(frame, rect, lock_id, conf, src, score):
    height, width = frame.shape[:2]
    x, y, w, h = rect
    return {
        "id": lock_id,
        "label": "TRACK",
        "confidence": round(float(conf), 3),
        "x": x / width,
        "y": y / height,
        "w": w / width,
        "h": h / height,
        "src": src,
        "score": round(float(score), 2),
    }


def _score(tracker, ok):
    try:
        return float(tracker.getTrackingScore())
    except cv2.error:
        return 1.0 if ok else 0.0


def _follow(tracker, frame):
    ok, bbox = tracker.update(frame)
    rect = _clamp(frame, bbox)
    return _score(tracker, ok), rect


def step(station, frame, lock_id, det, det_time, now):
    """The box to steer on, or None when the hold is lost. Camera thread only."""
    if frame is None or not lock_id:
        clear(station)
        return None
    with _lock:
        slot = _get(station)
        if slot["lock"] != lock_id:
            slot.update(_empty())
            slot["lock"] = lock_id
        fresh = det is not None and det_time != slot["seen"]
        if fresh:
            slot["seen"] = det_time
        tracker = slot["tracker"]
        if tracker is None:
            if not fresh:
                return None
            tracker = _tracker()
            if tracker is None:
                box = _as_box(frame, _rect(frame, det), lock_id, det.get("confidence", 0), "yolo", 1.0)
                slot["box"] = box
                return box
            rect = _rect(frame, det)
            tracker.init(frame, rect)
            slot["tracker"] = tracker
            slot["lost"] = None
            box = _as_box(frame, rect, lock_id, det.get("confidence", 0), "yolo", 1.0)
            slot["box"] = box
            return box
        score, rect = _follow(tracker, frame)
        if fresh:
            det_rect = _rect(frame, det)
            if score < _SCORE_MIN or _iou(det_rect, rect) < _IOU_AGREE:
                tracker = _tracker()
                if tracker is None:
                    box = _as_box(frame, det_rect, lock_id, det.get("confidence", 0), "yolo", 1.0)
                    slot["tracker"] = None
                    slot["box"] = box
                    return box
                tracker.init(frame, det_rect)
                slot["tracker"] = tracker
                slot["lost"] = None
                box = _as_box(frame, det_rect, lock_id, det.get("confidence", 0), "yolo", 1.0)
                slot["box"] = box
                return box
            rect = _clamp(frame, _fuse(det_rect, rect))
            src = "yolo"
            conf = det.get("confidence", 0)
            slot["lost"] = None
        else:
            src = "trk"
            conf = (slot["box"] or {}).get("confidence", 0)
            if score < _SCORE_MIN:
                slot["box"] = None
                if slot["lost"] is None:
                    slot["lost"] = now
                if now - slot["lost"] > _COAST_S:
                    slot["tracker"] = None
                return None
            slot["lost"] = None
        box = _as_box(frame, rect, lock_id, conf, src, score)
        slot["box"] = box
        return box


def _patch(frame, nx, ny):
    """Square around the click, about a tenth of the shorter side."""
    height, width = frame.shape[:2]
    side = max(16, int(round(_PATCH * min(width, height))))
    cx = int(round(float(nx) * width))
    cy = int(round(float(ny) * height))
    return _clamp(frame, (cx - side // 2, cy - side // 2, side, side))


def _picked(frame, rect, score):
    box = _as_box(frame, rect, PICK, score, "trk", score)
    box["label"] = "PICK"
    return box


def seed(station, frame, nx, ny):
    """Start one click track for this station. A new click replaces the previous one."""
    if station not in _pick or frame is None:
        return None
    tracker = _tracker()
    if tracker is None:
        return None
    rect = _patch(frame, nx, ny)
    try:
        tracker.init(frame, rect)
    except cv2.error:
        return None
    box = _picked(frame, rect, 1.0)
    with _lock:
        _pick[station] = {"tracker": tracker, "box": box, "lost": None}
    return box


def drop(station):
    with _lock:
        _pick[station] = None


def box(station):
    with _lock:
        slot = _pick.get(station)
        return None if not slot else slot.get("box")


def follow(station, frame, now):
    """Move the click track to this frame. None when there is no click track."""
    if station not in _pick or frame is None:
        return None
    with _lock:
        slot = _pick.get(station)
        if not slot or slot.get("tracker") is None:
            return None
        score, rect = _follow(slot["tracker"], frame)
        if score < _PICK_SCORE:
            if slot["lost"] is None:
                slot["lost"] = now
            if now - slot["lost"] > _PICK_COAST_S:
                _pick[station] = None
                return None
            last = slot.get("box")
            if last:
                last = dict(last)
                last["score"] = round(float(score), 2)
                slot["box"] = last
            return last
        slot["lost"] = None
        tracked = _picked(frame, rect, score)
        slot["box"] = tracked
        return tracked
