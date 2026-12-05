"""YOLO boxes with ids that stick to the same object across frames."""
import math
import threading

_model = None
_device = "cpu"
path = None
conf = 0.75
imgsz = 960
_lock = threading.Lock()
_next = {"gunner": 1, "commander": 1}
_prev = {"gunner": [], "commander": []}


def init(model_path, imgsz_, conf_):
    global path, conf, imgsz
    path, imgsz, conf = str(model_path), int(imgsz_), float(conf_)
    _load()


def _pick_device():
    """Ultralytics leaves a Mac on CPU unless MPS is requested. That path is a few frames per second."""
    try:
        import torch
        if torch.backends.mps.is_available():
            return "mps"
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


def _load():
    global _model, _device
    if _model is not None:
        return
    import numpy as np
    from ultralytics import YOLO
    model = YOLO(path)
    try:
        model.fuse()
    except Exception:
        pass
    dev = _pick_device()
    blank = np.zeros((720, 1280, 3), np.uint8)
    kw = dict(imgsz=imgsz, conf=conf, device=dev, verbose=False, max_det=15)
    model.predict(blank, **kw)
    model.predict(blank, **kw)
    _model, _device = model, dev
    print(f"detect: {dev} imgsz={imgsz}", flush=True)


def set_conf(value):
    global conf
    conf = float(value)


def reset(station):
    with _lock:
        _prev[station] = []


def _iou(a, b):
    ax2, ay2 = a["x"] + a["w"], a["y"] + a["h"]
    bx2, by2 = b["x"] + b["w"], b["y"] + b["h"]
    ix1, iy1 = max(a["x"], b["x"]), max(a["y"], b["y"])
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / union if union > 1e-9 else 0.0


def _bind(station, dets, prefer):
    """Keep ids on the nearest previous box. `prefer` is matched first so the selection is not stolen."""
    memory = _prev[station]
    order = sorted(
        range(len(memory)),
        key=lambda i: (0 if prefer and memory[i]["id"] == prefer else 1, memory[i].get("miss", 0)),
    )
    used = set()
    for i in order:
        old = memory[i]
        ocx, ocy = old["x"] + old["w"] / 2, old["y"] + old["h"] / 2
        best_j, best = None, -1.0
        for j, det in enumerate(dets):
            if j in used:
                continue
            dist = math.hypot(ocx - (det["x"] + det["w"] / 2), ocy - (det["y"] + det["h"] / 2))
            overlap = _iou(old, det)
            if overlap < 0.05 and dist > 0.25:
                continue
            score = overlap * 2 + max(0.0, 0.25 - dist)
            if score > best:
                best, best_j = score, j
        if best_j is None:
            memory[i] = {**old, "miss": old.get("miss", 0) + 1}
            continue
        used.add(best_j)
        det = dets[best_j]
        det["id"] = old["id"]
        memory[i] = {"id": old["id"], "x": det["x"], "y": det["y"], "w": det["w"], "h": det["h"], "miss": 0}
    kept = [item for item in memory if item.get("miss", 0) <= 8]
    for det in dets:
        if "id" in det:
            continue
        det["id"] = f"D{_next[station]}"
        _next[station] += 1
        kept.append({"id": det["id"], "x": det["x"], "y": det["y"], "w": det["w"], "h": det["h"], "miss": 0})
    _prev[station] = kept
    return dets


def boxes(frame, station="gunner", prefer=None):
    if _model is None:
        _load()
    result = _model.predict(
        frame, imgsz=imgsz, conf=conf, device=_device, verbose=False, max_det=15,
    )[0]
    if result.boxes is None or len(result.boxes) == 0:
        with _lock:
            return _bind(station, [], prefer)
    names = result.names or {}
    h, w = frame.shape[:2]
    rows = sorted(
        zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist(), result.boxes.cls.tolist()),
        key=lambda row: -row[1],
    )
    dets = []
    for xy, score, cls in rows:
        x1, y1, x2, y2 = xy
        dets.append({
            "label": str(names.get(int(cls), "drone")),
            "confidence": round(float(score), 3),
            "x": x1 / w, "y": y1 / h,
            "w": (x2 - x1) / w, "h": (y2 - y1) / h,
        })
    with _lock:
        return _bind(station, dets, prefer)
