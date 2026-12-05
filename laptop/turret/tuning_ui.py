"""Live PID tuning window: OpenCV sliders for pan and tilt gains plus a scrolling error plot.

Sliders write straight into the PDConfig objects the controller uses, so changes apply on the
next frame. The plot shows the last few seconds of aim error (solid) and commanded speed
(thin) per axis: overshoot and oscillation are visible at a glance.
"""
import re
import time
from collections import deque
from pathlib import Path
from typing import Deque, Tuple

import cv2
import numpy as np

from .simple_pd import PDConfig

WINDOW = "tuning"
# (field, slider max, scale): slider integer / scale = value
SLIDERS = (("kp", 1000, 100.0), ("ki", 300, 100.0), ("kd", 200, 100.0),
           ("deadband_deg", 300, 100.0), ("max_dps", 180, 1.0))
PAN_COLOR, TILT_COLOR = (255, 140, 0), (0, 170, 0)


class TuningUI:
    def __init__(self, pan_cfg: PDConfig, tilt_cfg: PDConfig, history_s: float = 6.0) -> None:
        self.cfgs = {"pan": pan_cfg, "tilt": tilt_cfg}
        self.history_s = history_s
        self.samples: Deque[Tuple[float, float, float, float, float]] = deque()
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        for axis, cfg in self.cfgs.items():
            for field, vmax, scale in SLIDERS:
                cv2.createTrackbar(f"{axis} {field}", WINDOW, int(round(getattr(cfg, field) * scale)), vmax,
                                   lambda _v: None)

    def poll(self) -> None:
        """Copy slider positions into the live configs."""
        for axis, cfg in self.cfgs.items():
            for field, _vmax, scale in SLIDERS:
                pos = cv2.getTrackbarPos(f"{axis} {field}", WINDOW)
                value = pos / scale
                if field == "max_dps":
                    value = max(1.0, value)
                setattr(cfg, field, value)

    def push(self, err_pan: float, err_tilt: float, v_pan: float, v_tilt: float) -> None:
        now = time.monotonic()
        self.samples.append((now, err_pan, err_tilt, v_pan, v_tilt))
        while self.samples and now - self.samples[0][0] > self.history_s:
            self.samples.popleft()

    def render(self, w: int = 640, h: int = 300, err_range: float = 10.0) -> None:
        img = np.full((h, w, 3), 255, np.uint8)
        mid = h // 2
        for deg in (-err_range, -err_range / 2, 0, err_range / 2, err_range):
            y = int(mid - deg / err_range * (h / 2 - 10))
            cv2.line(img, (0, y), (w, y), (200, 200, 200) if deg else (120, 120, 120), 1)
            cv2.putText(img, f"{deg:+.0f}", (2, y - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (90, 90, 90), 1)
        if len(self.samples) > 1:
            t_end = self.samples[-1][0]
            vscale = err_range / max(c.max_dps for c in self.cfgs.values())

            def pts(idx, scale):
                return np.array([[int(w - (t_end - s[0]) / self.history_s * w),
                                  int(mid - np.clip(s[idx] * scale, -err_range, err_range) / err_range * (h / 2 - 10))]
                                 for s in self.samples], np.int32)

            cv2.polylines(img, [pts(3, vscale)], False, PAN_COLOR, 1)
            cv2.polylines(img, [pts(4, vscale)], False, TILT_COLOR, 1)
            cv2.polylines(img, [pts(1, 1.0)], False, PAN_COLOR, 2)
            cv2.polylines(img, [pts(2, 1.0)], False, TILT_COLOR, 2)
            last = self.samples[-1]
            cv2.putText(img, f"pan err {last[1]:+5.2f}  tilt err {last[2]:+5.2f} deg", (40, 18),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 40, 40), 1)
        cv2.putText(img, f"thick = error (deg, +-{err_range:.0f})   thin = speed command   blue pan, green tilt",
                    (40, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (60, 60, 60), 1)
        cv2.imshow(WINDOW, img)

    def yaml_block(self) -> str:
        def one(c: PDConfig) -> str:
            return (f"{{kp: {c.kp:.2f}, ki: {c.ki:.2f}, kd: {c.kd:.2f}, "
                    f"deadband_deg: {c.deadband_deg:.2f}, max_dps: {c.max_dps:.0f}}}")
        return (f"  pd:                       # used when controller: pd (saved from the tuning window)\n"
                f"    pan:  {one(self.cfgs['pan'])}\n"
                f"    tilt: {one(self.cfgs['tilt'])}\n")

    def save(self, config_path: Path) -> None:
        """Replace the tracking.pd block in config.yaml, leaving the rest of the file untouched."""
        text = config_path.read_text()
        new, n = re.subn(r"^  pd:.*\n(?:    .*\n)*", self.yaml_block(), text, count=1, flags=re.M)
        if n == 0:
            raise ValueError("no '  pd:' block under tracking: in config.yaml")
        config_path.write_text(new)
