"""Detectors turn a frame into target boxes. Everything else only sees Detection objects,
so your own drone model plugs in by implementing detect(frame) -> List[Detection]."""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import cv2
import numpy as np


@dataclass
class Detection:
    cx: float  # box centre, pixels
    cy: float
    w: float
    h: float
    conf: float
    label: str = "target"


class ColorDetector:
    """Largest blob inside an HSV range. For bench tests with a coloured ball before the drone model."""

    def __init__(self, hsv_lower, hsv_upper, min_area: int = 150) -> None:
        self.lower = np.array(hsv_lower, dtype=np.uint8)
        self.upper = np.array(hsv_upper, dtype=np.uint8)
        self.min_area = min_area
        self.last_mask: Optional[np.ndarray] = None

    def pick_color(self, frame: np.ndarray, x: int, y: int, h_tol: int = 10, sv_tol: int = 60) -> None:
        """Retune the HSV range around the median colour of a small patch at (x, y)."""
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        patch = hsv[max(0, y - 4):y + 5, max(0, x - 4):x + 5].reshape(-1, 3)
        h, s, v = (int(c) for c in np.median(patch, axis=0))
        # Hue wraps at 180 (red sits at both ends); clamp instead of wrapping to keep one range.
        self.lower = np.array([max(0, h - h_tol), max(40, s - sv_tol), max(40, v - sv_tol)], dtype=np.uint8)
        self.upper = np.array([min(179, h + h_tol), 255, 255], dtype=np.uint8)

    def detect(self, frame: np.ndarray) -> List[Detection]:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, self.lower, self.upper)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        self.last_mask = mask
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        out = []
        for c in contours:
            area = cv2.contourArea(c)
            if area < self.min_area:
                continue
            x, y, w, h = cv2.boundingRect(c)
            out.append(Detection(x + w / 2, y + h / 2, w, h, conf=min(1.0, area / 5000.0), label="blob"))
        return sorted(out, key=lambda d: d.w * d.h, reverse=True)


class YoloDetector:
    """Ultralytics YOLO model (.pt / .onnx / .engine). `pip install ultralytics` to use it."""

    def __init__(self, model_path: str, conf: float = 0.4, classes: Optional[List[int]] = None) -> None:
        from ultralytics import YOLO  # imported lazily: optional dependency
        self.model = YOLO(model_path)
        self.conf = conf
        self.classes = classes

    def detect(self, frame: np.ndarray) -> List[Detection]:
        result = self.model(frame, conf=self.conf, classes=self.classes, verbose=False)[0]
        out = []
        for box in result.boxes:
            cx, cy, w, h = box.xywh[0].tolist()
            cls = int(box.cls[0])
            out.append(Detection(cx, cy, w, h, float(box.conf[0]), result.names.get(cls, str(cls))))
        return sorted(out, key=lambda d: d.conf, reverse=True)


def make_detector(cfg: Dict[str, Any]):
    kind = cfg["type"]
    if kind == "color":
        c = cfg["color"]
        return ColorDetector(c["hsv_lower"], c["hsv_upper"], c.get("min_area", 150))
    if kind == "yolo":
        y = cfg["yolo"]
        return YoloDetector(y["model"], y.get("conf", 0.4), y.get("classes"))
    raise ValueError(f"unknown detector type: {kind}")


def pick_target(dets: List[Detection], prev: Optional[Detection], max_jump_px: float = 200.0,
                min_area_frac: float = 0.25) -> Optional[Detection]:
    """Stick with the detection nearest the previous target, so a second object doesn't steal the lock."""
    if not dets:
        return None
    # Drop small fragments (a bangle, part of a hand) next to the real target.
    biggest = max(d.w * d.h for d in dets)
    dets = [d for d in dets if d.w * d.h >= min_area_frac * biggest]
    if prev is None:
        return dets[0]
    nearest = min(dets, key=lambda d: (d.cx - prev.cx) ** 2 + (d.cy - prev.cy) ** 2)
    if (nearest.cx - prev.cx) ** 2 + (nearest.cy - prev.cy) ** 2 <= max_jump_px ** 2:
        return nearest
    return dets[0]
