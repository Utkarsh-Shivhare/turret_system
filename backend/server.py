"""MJPEG after detection, plus the routes the HUD calls.

    python -m backend.server
"""
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import cv2
import numpy as np

from backend import commands, config, detect, follow, gimbal, hold, sources

cfg = config.load()
_DIST = config.ROOT / "app" / "dist"
_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json",
    ".map": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".mp4": "video/mp4",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
raw_jpegs = {}
det_jpegs = {}
trace_jpegs = {}
latest = {}
found = {"gunner": [], "commander": []}
found_at = {"gunner": 0.0, "commander": 0.0}
_trail = {"gunner": [], "commander": []}
errors = {"gunner": None, "commander": None}
_state = threading.Lock()


def _blank(text):
    img = np.zeros((480, 640, 3), np.uint8)
    cv2.putText(img, text[:70], (16, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 180), 1)
    return _jpg(img)


def _jpg(img):
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
    return buf.tobytes() if ok else b""


def _paint(frame, boxes, lock_id, tracing, trail):
    out = frame.copy()
    h, w = out.shape[:2]
    limit = float((cfg.get("track") or {}).get("on_target_deg", 1.0))
    locked = next((box for box in boxes if box["id"] == lock_id), None)
    on_target = False
    if locked is not None:
        ex = (locked["x"] + locked["w"] / 2 - 0.5) * cfg["hfov"]
        ey = (locked["y"] + locked["h"] / 2 - 0.5) * cfg["vfov"]
        on_target = (ex * ex + ey * ey) ** 0.5 <= limit
    for box in boxes:
        x, y = int(box["x"] * w), int(box["y"] * h)
        bw, bh = int(box["w"] * w), int(box["h"] * h)
        if box["id"] == lock_id and tracing:
            color = (0, 220, 0) if on_target else (0, 220, 255)
        elif box["id"] == lock_id:
            color = (0, 0, 255)
        else:
            color = (0, 220, 255)
        cv2.rectangle(out, (x, y), (x + bw, y + bh), color, 2)
        cv2.putText(out, f"{box['id']} {box['confidence']:.2f}", (x, max(14, y - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
    if tracing and trail:
        pts = [(int(px * w), int(py * h)) for px, py in trail]
        for a, b in zip(pts, pts[1:]):
            cv2.line(out, a, b, (80, 220, 80), 2, cv2.LINE_AA)
        cv2.line(out, pts[-1], (w // 2, h // 2), (80, 255, 80), 1, cv2.LINE_AA)
        cv2.circle(out, pts[-1], 4, (80, 255, 80), -1, cv2.LINE_AA)
    return _jpg(out)


def _hold_jpg(frame, box):
    """Live frame with the box the PID is steering on."""
    out = frame.copy()
    height, width = out.shape[:2]
    x, y = int(box["x"] * width), int(box["y"] * height)
    bw, bh = max(2, int(box["w"] * width)), max(2, int(box["h"] * height))
    color = (80, 220, 80) if box.get("src") == "trk" else (0, 220, 255)
    cv2.rectangle(out, (x, y), (x + bw, y + bh), color, 2)
    tag = "VIT" if box.get("src") == "trk" else "YOLO"
    cv2.putText(
        out, f"{tag} {box.get('score', 0):.2f}", (x, max(14, y - 6)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA,
    )
    cx, cy = x + bw // 2, y + bh // 2
    cv2.line(out, (cx, cy), (width // 2, height // 2), color, 1, cv2.LINE_AA)
    return _jpg(out)


def _drop_hold(name):
    hold.clear(name)
    with _state:
        trace_jpegs.pop(name, None)


def _steer(name, frame, now):
    """Steer on the VitTrack hold. A lost hold commands zero, never a blind slew."""
    if not commands.trace_on(name):
        _drop_hold(name)
        return
    if frame is None:
        commands.drive(name, 0.0, 0.0)
        return
    with _state:
        boxes = list(found.get(name) or [])
        seen = found_at.get(name, 0.0)
    lock_id = commands.lock_of(name)
    if lock_id == hold.PICK:
        box = hold.box(name)
        if box is None or box.get("score", 0) < 0.3:
            follow.reset(name)
            commands.drive(name, 0.0, 0.0)
            with _state:
                trace_jpegs.pop(name, None)
            return
        jpg = _hold_jpg(frame, box)
        with _state:
            trace_jpegs[name] = jpg
        height, width = frame.shape[:2]
        pan_dps, tilt_dps = follow.on_box(name, box, width, height, now)
        commands.drive(name, pan_dps, tilt_dps)
        return
    det = next((item for item in boxes if item["id"] == lock_id), None)
    box = hold.step(name, frame, lock_id, det, seen, now)
    if box is None:
        follow.reset(name)
        commands.drive(name, 0.0, 0.0)
        with _state:
            trace_jpegs.pop(name, None)
        return
    jpg = _hold_jpg(frame, box)
    with _state:
        trace_jpegs[name] = jpg
    height, width = frame.shape[:2]
    pan_dps, tilt_dps = follow.on_box(name, box, width, height, now)
    commands.drive(name, pan_dps, tilt_dps)


def _view_jpg(name, frame):
    """Live picture. Last boxes are drawn on this frame, so the stream is not stuck at model speed."""
    if commands.trace_on(name):
        return _jpg(frame)
    with _state:
        boxes = list(found[name]) if commands.ai_on(name) else []
        trail = list(_trail[name])
    picked = hold.box(name)
    if picked:
        boxes.append(picked)
    if not boxes and not trail:
        return _jpg(frame)
    return _paint(frame, boxes, commands.lock_of(name), False, trail)


def _camera_loop():
    """Publish the live camera. Detection never blocks this."""
    last = time.monotonic()
    while True:
        now = time.monotonic()
        dt = min(0.2, now - last)
        last = now
        for name in ("gunner", "commander"):
            frame = sources.read(name)
            ai = commands.ai_on(name)
            if frame is None:
                err = sources.error(name) or "no signal"
                jpg, kept = _blank(err), None
            else:
                err, jpg, kept = None, _view_jpg(name, frame), frame
            with _state:
                raw_jpegs[name] = jpg
                errors[name] = err
                if kept is not None:
                    latest[name] = kept
                if not ai:
                    found[name] = []
                    det_jpegs.pop(name, None)
            if frame is not None:
                picked = hold.follow(name, frame, now)
                if picked is None and commands.lock_of(name) == hold.PICK:
                    commands.set_lock(name, None)
            _steer(name, frame, now)
        commands.tick(dt)
        time.sleep(0.02)


def _detect_loop():
    """Update boxes for stations whose AI is on. The camera loop draws them."""
    while True:
        busy = False
        for name in ("gunner", "commander"):
            if not commands.ai_on(name):
                continue
            busy = True
            with _state:
                frame = latest.get(name)
                frame = None if frame is None else frame.copy()
            if frame is None:
                continue
            lock_id = commands.lock_of(name)
            try:
                boxes = detect.boxes(frame, name, lock_id)
            except Exception as exc:
                print(f"detect: {name} {exc}", flush=True)
                time.sleep(2)
                continue
            tracing = commands.trace_on(name)
            box = next((item for item in boxes if item["id"] == lock_id), None)
            with _state:
                if tracing and box is not None:
                    _trail[name].append((box["x"] + box["w"] / 2, box["y"] + box["h"] / 2))
                    del _trail[name][:-20]
                else:
                    _trail[name] = []
                if commands.ai_on(name):
                    found[name] = boxes
                    found_at[name] = time.monotonic()
                else:
                    found[name] = []
        if not busy:
            time.sleep(0.05)


def _snapshot():
    state = commands.view()
    state["conf"] = detect.conf
    state["feeds"] = {
        name: {
            "eo": {"kind": st["eo"]["kind"], "source": str(st["eo"]["source"])},
            "ir": {"kind": st["ir"]["kind"], "source": str(st["ir"]["source"])},
        }
        for name, st in cfg["stations"].items()
    }
    state["track"] = follow.gains()
    state["sticks"] = _sticks()
    state["motors"] = _motors()
    state["gimbals"] = _gimbal_state()
    now = time.monotonic()
    held = {name: hold.view(name) for name in ("gunner", "commander")}
    with _state:
        for name in ("gunner", "commander"):
            boxes = list(found[name])
            picked = hold.box(name)
            if picked:
                boxes.append(picked)
            state[name]["boxes"] = boxes
            state[name]["error"] = errors[name]
            state[name]["aim"] = follow.aim(name, now)
            state[name]["hold"] = held[name]
    return state


_cams = {"at": 0.0, "rows": []}


def _darwin_cameras():
    rows = []
    try:
        out = subprocess.check_output(
            ["swift", "-e",
             "import AVFoundation\n"
             "let types: [AVCaptureDevice.DeviceType] = [.builtInWideAngleCamera, .external, .deskViewCamera]\n"
             "let s = AVCaptureDevice.DiscoverySession(deviceTypes: types, mediaType: .video, position: .unspecified)\n"
             "for (i,d) in s.devices.enumerated() { print(i, d.localizedName) }\n"],
            text=True, timeout=8, stderr=subprocess.DEVNULL,
        )
        for line in out.splitlines():
            index, _, name = line.partition(" ")
            if index.isdigit() and name:
                rows.append({"index": index, "name": name})
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return rows


def _v4l_cameras():
    rows = []
    root = Path("/sys/class/video4linux")
    if not root.is_dir():
        return rows
    for dev in sorted(root.glob("video*")):
        index = dev.name.removeprefix("video")
        if not index.isdigit():
            continue
        try:
            name = (dev / "name").read_text().strip()
        except OSError:
            name = dev.name
        rows.append({"index": index, "name": name or dev.name})
    return rows


def _camera_list():
    now = time.monotonic()
    if _cams["rows"] and now - _cams["at"] < 20:
        return _cams["rows"]
    rows = _darwin_cameras() if sys.platform == "darwin" else _v4l_cameras()
    if not rows:
        rows = [{"index": "0", "name": "Camera 0"}, {"index": "1", "name": "Camera 1"}]
    _cams["at"], _cams["rows"] = now, rows
    return rows


def _hud_file(url_path):
    """Built HUD, when app/dist exists. API and streams stay on this same server."""
    index = _DIST / "index.html"
    if not index.is_file():
        return None
    rel = urlparse(url_path).path
    if rel.startswith("/api") or rel.startswith("/stream"):
        return None
    root = _DIST.resolve()
    name = rel.lstrip("/")
    if name:
        candidate = (root / name).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return None
        if candidate.is_file():
            return candidate
        if "." in Path(name).name:
            return None
    return index


def _set_source(station, body):
    if station not in cfg["stations"]:
        return "unknown station"
    sensor = str(body.get("sensor", "")).lower()
    kind = str(body.get("kind", "")).lower()
    source = str(body.get("source", "")).strip()
    if sensor not in ("eo", "ir"):
        return "sensor must be EO or IR"
    if kind not in ("usb", "file", "rtsp"):
        return "kind must be usb, file, or rtsp"
    if not source:
        return "source is empty"
    if kind == "usb" and not source.isdigit():
        return "usb source is the camera index"
    if kind == "rtsp" and not source.startswith(("rtsp://", "rtsps://")):
        return "rtsp source must start with rtsp://"
    cfg["stations"][station][sensor] = {"kind": kind, "source": source}
    config.save(cfg)
    if commands.view()[station]["sensor"].lower() == sensor:
        _apply_sensor(station, "IR" if sensor == "ir" else "EO")
    return None


def _drop_pick(station):
    hold.drop(station)
    if commands.lock_of(station) == hold.PICK:
        commands.set_lock(station, None)
        follow.reset(station)
        commands.drive(station, 0.0, 0.0)


def _seed_pick(station, body):
    if station not in found:
        return "unknown station"
    try:
        nx, ny = float(body.get("x")), float(body.get("y"))
    except (TypeError, ValueError):
        return "click needs x and y"
    if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
        return "click is outside the frame"
    with _state:
        frame = latest.get(station)
        frame = None if frame is None else frame.copy()
    if frame is None:
        return "no signal"
    if hold.seed(station, frame, nx, ny) is None:
        return "tracker unavailable"
    commands.set_lock(station, hold.PICK)
    follow.reset(station)
    return None


def _apply_sensor(station, mode):
    key = mode.lower()
    src = cfg["stations"][station][key]
    commands.set_sensor(station, "IR" if key == "ir" else "EO")
    commands.set_lock(station, None)
    sources.use(station, src["kind"], config.resolve(src))
    detect.reset(station)
    follow.reset(station)
    hold.drop(station)
    _drop_hold(station)
    with _state:
        det_jpegs.pop(station, None)
        latest.pop(station, None)
        found[station] = []
        found_at[station] = 0.0
        _trail[station] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, content_type):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path):
        data = path.read_bytes()
        kind = _MIME.get(path.suffix.lower(), "application/octet-stream")
        self._send(200, data, kind)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        hud = _hud_file(self.path)
        if hud is not None:
            return self._file(hud)
        if self.path in ("/", "/index.html"):
            page = (
                "<!doctype html><meta charset=utf-8><title>Feeds</title>"
                "<body style='margin:0;background:#111;color:#ddd;font:14px monospace'>"
                "<p style='padding:8px'>Gunner: C270 USB &nbsp; Commander: DJI video"
                " &nbsp; <a href='/api/state'>state</a></p>"
                "<div style='display:flex;height:calc(100vh - 36px)'>"
                "<img src='/stream/gunner' style='width:50%;height:100%;object-fit:contain;background:#000'>"
                "<img src='/stream/commander' style='width:50%;height:100%;object-fit:contain;background:#000'>"
                "</div>"
            )
            return self._send(200, page.encode(), "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._send(200, _snapshot(), "application/json")
        if self.path == "/api/cameras":
            return self._send(200, {"cameras": _camera_list()}, "application/json")
        if self.path == "/api/motor-ports":
            return self._send(200, {"ports": _motor_ports()}, "application/json")
        if self.path.startswith("/stream/"):
            bits = [p for p in urlparse(self.path).path.split("/") if p]
            if len(bits) == 4 and bits[2] == "raw":
                return self._raw_stream(bits[1], bits[3])
            station = bits[-1] if bits else ""
            if station not in found:
                return self._send(404, {"error": "unknown station"}, "application/json")
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            try:
                while True:
                    show_trace = commands.trace_on(station)
                    with _state:
                        jpg = trace_jpegs.get(station) if show_trace else None
                        if not jpg:
                            jpg = raw_jpegs.get(station, b"")
                    if jpg:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")
                        self.wfile.flush()
                    time.sleep(0.03)
            except (BrokenPipeError, ConnectionResetError, OSError):
                return
        self._send(404, {"error": "not found"}, "application/json")

    def _raw_stream(self, station, sensor):
        """Unmarked frames for one configured sensor, even when detection is on."""
        sensor = sensor.lower()
        if station not in cfg["stations"] or sensor not in ("eo", "ir"):
            return self._send(404, {"error": "unknown feed"}, "application/json")
        src = cfg["stations"][station][sensor]
        key = f"raw:{station}:{sensor}"
        sources.use(key, src["kind"], config.resolve(src))
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while True:
                frame = sources.read(key)
                jpg = _jpg(frame) if frame is not None else b""
                if jpg:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n")
                    self.wfile.flush()
                time.sleep(0.05)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def do_POST(self):
        parts = [p for p in self.path.split("/") if p]
        body = self._body()
        station = parts[2] if len(parts) > 2 and parts[0] == "api" and parts[1] == "station" else None
        action = parts[3] if station else None
        if action == "nudge":
            who = body.get("by")
            if who not in ("gunner", "commander"):
                who = None
            commands.add(
                station,
                float(body.get("pan", 0)),
                float(body.get("tilt", 0)),
                manual=True,
                by=who,
                seq=body.get("seq"),
            )
        elif action == "sensor":
            _apply_sensor(station, body["mode"])
        elif action == "source":
            err = _set_source(station, body)
            if err:
                return self._send(400, {"error": err}, "application/json")
        elif action == "pick":
            if body.get("drop"):
                _drop_pick(station)
            else:
                err = _seed_pick(station, body)
                if err:
                    return self._send(400, {"error": err}, "application/json")
        elif action == "lock":
            commands.set_lock(station, body.get("id"))
            follow.reset(station)
            _drop_hold(station)
        elif action == "trace":
            commands.set_trace(station, body.get("on"))
            if not body.get("on"):
                _drop_hold(station)
            with _state:
                _trail[station] = []
        elif action == "ai":
            commands.set_ai(station, body.get("on"))
            if not body.get("on"):
                _drop_hold(station)
                with _state:
                    det_jpegs.pop(station, None)
                    found[station] = []
        elif action == "zero":
            commands.zero({"gunner": "gunner", "commander": "commander"}.get(station, station))
        elif action == "limits":
            commands.set_limits(station, body)
        elif parts == ["api", "commander", "fire"]:
            commands.set_fire(body.get("on"))
        elif parts == ["api", "safety"]:
            commands.set_safety(body.get("on"))
        elif parts == ["api", "estop"]:
            commands.set_estop(body.get("on"))
        elif parts == ["api", "reload"]:
            commands.reload()
        elif parts == ["api", "conf"]:
            detect.set_conf(body["value"])
        elif parts == ["api", "track"]:
            err = _set_track(body)
            if err:
                return self._send(400, {"error": err}, "application/json")
        elif parts == ["api", "sticks"]:
            err = _set_sticks(body)
            if err:
                return self._send(400, {"error": err}, "application/json")
        elif parts == ["api", "motors"]:
            err = _set_motors(body)
            if err:
                return self._send(400, {"error": err}, "application/json")
            return self._send(200, {"ok": True, "motors": _motors()}, "application/json")
        elif parts == ["api", "gimbal"]:
            err = _set_gimbal(body)
            if err:
                return self._send(400, {"error": err}, "application/json")
            host = str(body.get("host", "")).strip()
            row = next((item for item in _gimbal_state() if item["host"] == host), None)
            return self._send(200, {"ok": True, "gimbal": row}, "application/json")
        elif parts == ["api", "zero"]:
            commands.zero(body.get("which", "ALL"))
        else:
            return self._send(404, {"error": "not found"}, "application/json")
        self._send(200, {"ok": True}, "application/json")


_PD_LIMITS = {
    "kp": (0.0, 10.0),
    "ki": (0.0, 3.0),
    "kd": (0.0, 2.0),
    "deadband_deg": (0.0, 3.0),
    "max_dps": (1.0, 180.0),
}


def _num(block, key, fallback, lo, hi):
    try:
        value = float(block.get(key, fallback))
    except (TypeError, ValueError):
        return None
    if value != value:
        return None
    return max(lo, min(hi, value))


def _set_track(body):
    cur = cfg.setdefault("track", {})
    def axis(name):
        src = body.get(name) if isinstance(body.get(name), dict) else {}
        prev = cur.get(name) or {}
        out = {}
        for key, (lo, hi) in _PD_LIMITS.items():
            value = _num(src, key, prev.get(key, lo), lo, hi)
            if value is None:
                return None
            out[key] = round(value, 2)
        return out
    pan, tilt = axis("pan"), axis("tilt")
    if pan is None or tilt is None:
        return "track gains must be numbers"
    try:
        pan_sign = 1 if float(body.get("pan_sign", cur.get("pan_sign", 1))) >= 0 else -1
        tilt_sign = 1 if float(body.get("tilt_sign", cur.get("tilt_sign", 1))) >= 0 else -1
    except (TypeError, ValueError):
        return "sign must be a number"
    on_target = _num(body, "on_target_deg", cur.get("on_target_deg", 1.0), 0.0, 5.0)
    if on_target is None:
        return "center error must be a number"
    block = {
        "pan_sign": pan_sign,
        "tilt_sign": tilt_sign,
        "lost_timeout_s": float(cur.get("lost_timeout_s", 0.5)),
        "on_target_deg": round(on_target, 2),
        "pan": pan,
        "tilt": tilt,
    }
    cfg["track"] = block
    follow.set_gains(block)
    config.save(cfg)
    return None


_STICK_LIMITS = {
    "speed": (0.2, 3.0),
    "sensitivity": (0.4, 2.5),
    "deadzone": (0.0, 0.35),
    "pan_gain": (0.2, 3.0),
    "tilt_gain": (0.2, 3.0),
    "nudge": (0.2, 8.0),
}
_STICK0 = {
    "speed": 1.0,
    "sensitivity": 1.0,
    "deadzone": 0.05,
    "pan_gain": 1.4,
    "tilt_gain": 1.1,
    "nudge": 1.5,
    "invert_pan": False,
    "invert_tilt": False,
}


def _sticks():
    saved = cfg.get("sticks") or {}
    out = {}
    for name in ("gunner", "commander"):
        src = saved.get(name) if isinstance(saved.get(name), dict) else {}
        row = {}
        for key, (lo, hi) in _STICK_LIMITS.items():
            value = _num(src, key, _STICK0[key], lo, hi)
            row[key] = _STICK0[key] if value is None else round(value, 2)
        row["invert_pan"] = bool(src.get("invert_pan", _STICK0["invert_pan"]))
        row["invert_tilt"] = bool(src.get("invert_tilt", _STICK0["invert_tilt"]))
        out[name] = row
    return out


def _set_sticks(body):
    if not isinstance(body, dict):
        return "sticks must be an object"
    cur = cfg.get("sticks") or {}
    block = {}
    for name in ("gunner", "commander"):
        src = body.get(name) if isinstance(body.get(name), dict) else {}
        prev = cur.get(name) if isinstance(cur.get(name), dict) else {}
        merged = {**_STICK0, **prev}
        row = {}
        for key, (lo, hi) in _STICK_LIMITS.items():
            value = _num(src, key, merged.get(key, _STICK0[key]), lo, hi)
            if value is None:
                return "stick values must be numbers"
            row[key] = round(value, 2)
        row["invert_pan"] = bool(src.get("invert_pan", merged.get("invert_pan", False)))
        row["invert_tilt"] = bool(src.get("invert_tilt", merged.get("invert_tilt", False)))
        block[name] = row
    cfg["sticks"] = block
    config.save(cfg)
    return None


_MOTOR_LIMITS = {
    "max_rpm": (30, 1000),
    "max_dps": (1, 180),
    "accel_ms": (10, 2000),
    "decel_ms": (10, 2000),
}
_MOTOR0 = {"max_rpm": 300, "max_dps": 26, "accel_ms": 80, "decel_ms": 80, "sign": 1}


def _saved_motor(station, axis):
    return commands._saved_motor(cfg, station, axis)


def _motor_view(station, axis):
    from backend import pan_motor
    src = _saved_motor(station, axis)
    row = {"sign": 1 if float(src.get("sign", 1) or 1) >= 0 else -1}
    for key, (lo, hi) in _MOTOR_LIMITS.items():
        fallback = 24 if axis == "tilt" and key == "max_dps" else _MOTOR0[key]
        value = _num(src, key, fallback, lo, hi)
        row[key] = fallback if value is None else (int(value) if key != "max_dps" else round(value, 1))
    live = (pan_motor.status().get(station) or {}).get(axis) or {}
    row["port"] = str(src.get("port") or "")
    row["connected"] = bool(live.get("connected"))
    row["error"] = "" if row["connected"] else pan_motor.last_error(f"{station}_{axis}")
    return row


def _motors():
    return {
        station: {axis: _motor_view(station, axis) for axis in ("pan", "tilt")}
        for station in ("gunner", "commander")
    }


def _motor_ports():
    from backend import pan_motor
    saved = []
    for station in ("gunner", "commander"):
        for axis in ("pan", "tilt"):
            saved.append(str(_saved_motor(station, axis).get("port") or ""))
    return pan_motor.list_ports(saved)


def _motor_port(src, fallback):
    if not isinstance(src, dict) or "port" not in src:
        return str(fallback or "")
    text = str(src.get("port") or "").strip()
    if any(ch in text for ch in "\n\r\x00") or ".." in text:
        return None
    if text and not text.startswith("/dev/"):
        return None
    return text


def _axis_row(station, axis, src):
    cur = _saved_motor(station, axis)
    row = dict(cur)
    for key, (lo, hi) in _MOTOR_LIMITS.items():
        fallback = _motor_view(station, axis)[key]
        value = _num(src, key, fallback, lo, hi)
        if value is None:
            return None
        row[key] = int(value) if key != "max_dps" else round(value, 1)
    try:
        row["sign"] = 1 if float(src.get("sign", row.get("sign", 1))) >= 0 else -1
    except (TypeError, ValueError):
        return None
    port = _motor_port(src, row.get("port"))
    if port is None:
        return None
    row["port"] = port
    row["_changed"] = port != str(cur.get("port") or "")
    return row


def _set_motors(body):
    if not isinstance(body, dict):
        return "motors must be an object"
    from backend import pan_motor
    reconnect = str(body.get("reconnect") or "")
    if reconnect in ("pan", "tilt"):
        reconnect = f"gunner.{reconnect}"
    if reconnect and reconnect not in ("gunner.pan", "gunner.tilt", "commander.pan", "commander.tilt"):
        return "reconnect must name a station shaft"
    parsed = {}
    for station in ("gunner", "commander"):
        block = body.get(station) if isinstance(body.get(station), dict) else {}
        parsed[station] = {}
        for axis in ("pan", "tilt"):
            src = block.get(axis) if isinstance(block.get(axis), dict) else {}
            if station == "gunner" and not block and isinstance(body.get(axis), dict):
                src = body.get(axis)
            row = _axis_row(station, axis, src)
            if row is None:
                if "port" in src and _motor_port(src, "") is None:
                    return "port must be a device path"
                return "motor values must be numbers"
            parsed[station][axis] = row
    cfg["motors"] = {
        station: {
            axis: {key: value for key, value in parsed[station][axis].items() if key != "_changed"}
            for axis in ("pan", "tilt")
        }
        for station in ("gunner", "commander")
    }
    cfg["pan_motor"] = dict(cfg["motors"]["gunner"]["pan"])
    cfg["tilt_motor"] = dict(cfg["motors"]["gunner"]["tilt"])
    for station in ("gunner", "commander"):
        for axis in ("pan", "tilt"):
            row = cfg["motors"][station][axis]
            name = f"{station}_{axis}"
            pan_motor.tune(
                name,
                max_rpm=row["max_rpm"],
                max_dps=row["max_dps"],
                accel_ms=row["accel_ms"],
                decel_ms=row["decel_ms"],
                sign=row["sign"],
            )
            if parsed[station][axis]["_changed"] or reconnect == f"{station}.{axis}":
                pan_motor.reconnect(name, row)
    config.save(cfg)
    return None


def _gimbal_state():
    saved = cfg.get("gimbals") or {}
    hosts = []
    for station in cfg["stations"].values():
        for key in ("eo", "ir"):
            src = station[key]
            if src.get("kind") != "rtsp":
                continue
            host = urlparse(str(src.get("source") or "")).hostname
            if host and host not in hosts:
                hosts.append(host)
    rows = []
    for host in hosts:
        row = saved.get(host) or {}
        rows.append({
            "host": host,
            "port": int(row.get("port", 5000)),
            "pan": float(row.get("pan", 0)),
            "tilt": float(row.get("tilt", 0)),
            "zoom": _zoom_level(row.get("zoom", 1)),
            "zoomIr": _zoom_level(row.get("zoom_ir", 1)),
            "saved": host in saved,
            "follow": bool(row.get("follow", False)),
            "rev": int(row.get("rev") or 0),
            "minPan": gimbal.PAN[0], "maxPan": gimbal.PAN[1],
            "minTilt": gimbal.TILT[0], "maxTilt": gimbal.TILT[1],
        })
    return rows


def _zoom_level(value):
    try:
        level = float(value)
    except (TypeError, ValueError):
        level = 1.0
    level = round(level * 2) / 2
    return max(1.0, min(30.0, level))


def _zoom_key(sensor):
    return "zoom_ir" if sensor == "ir" else "zoom"


def _store_gimbal(host, port, known, **fields):
    row = dict(known)
    row["port"] = port
    row.update(fields)
    row["rev"] = int(row.get("rev") or 0) + 1
    cfg.setdefault("gimbals", {})[host] = row
    config.save(cfg)
    return row


def _set_gimbal(body):
    host = str(body.get("host", "")).strip()
    if not host or " " in host:
        return "host is empty"
    known = (cfg.get("gimbals") or {}).get(host) or {}
    port = int(body.get("port") or known.get("port") or 5000)
    raw_zoom = body.get("zoom")
    if isinstance(raw_zoom, (int, float)) and not isinstance(raw_zoom, bool):
        sensor = str(body.get("sensor") or "eo").lower()
        if sensor not in ("eo", "ir"):
            return "sensor must be EO or IR"
        target = _zoom_level(raw_zoom)
        steps = int(round((target - _zoom_level(known.get(_zoom_key(sensor), 1))) * 2))
        try:
            if steps:
                gimbal.zoom_steps(host, port, steps, sensor)
        except OSError as exc:
            return str(exc)
        _store_gimbal(host, port, known, **{_zoom_key(sensor): target})
        return None
    if "steps" in body:
        sensor = str(body.get("sensor") or "eo").lower()
        if sensor not in ("eo", "ir"):
            return "sensor must be EO or IR"
        try:
            steps = int(body.get("steps"))
        except (TypeError, ValueError):
            return "zoom steps must be a number"
        try:
            steps = gimbal.zoom_steps(host, port, steps, sensor)
        except OSError as exc:
            return str(exc)
        target = _zoom_level(_zoom_level(known.get(_zoom_key(sensor), 1)) + steps * 0.5)
        _store_gimbal(host, port, known, **{_zoom_key(sensor): target})
        return None
    if isinstance(raw_zoom, str) and raw_zoom.lower() in ("in", "out"):
        sensor = str(body.get("sensor") or "eo").lower()
        if sensor not in ("eo", "ir"):
            return "sensor must be EO or IR"
        direction = raw_zoom.lower()
        try:
            gimbal.zoom(host, port, direction, sensor)
        except OSError as exc:
            return str(exc)
        delta = 0.5 if direction == "in" else -0.5
        target = _zoom_level(_zoom_level(known.get(_zoom_key(sensor), 1)) + delta)
        _store_gimbal(host, port, known, **{_zoom_key(sensor): target})
        return None
    if "follow" in body and "pan" not in body:
        if not isinstance(body.get("follow"), bool):
            return "follow must be true or false"
        follow_on = body["follow"]
        try:
            gimbal.mode(host, port, follow_on)
        except OSError as exc:
            return str(exc)
        _store_gimbal(host, port, known, follow=follow_on)
        return None
    try:
        pan = float(body["pan"])
        tilt = float(body["tilt"])
    except (KeyError, TypeError, ValueError):
        return "pan and tilt are required"
    try:
        pan, tilt = gimbal.move(host, port, pan, tilt)
    except OSError as exc:
        return str(exc)
    _store_gimbal(host, port, known, pan=pan, tilt=tilt)
    return None


def _recall_gimbals():
    for host, row in list((cfg.get("gimbals") or {}).items()):
        port = row.get("port", 5000)
        try:
            if "follow" in row:
                gimbal.mode(host, port, bool(row.get("follow")))
            if "pan" in row or "tilt" in row:
                gimbal.move(host, port, row.get("pan", 0), row.get("tilt", 0))
        except OSError:
            continue


def _open_configured():
    for name, station in cfg["stations"].items():
        mode = station["active"]
        commands.set_sensor(name, "IR" if mode == "ir" else "EO")
        commands.set_limits(name, station["limits"])
        src = station[mode]
        sources.use(name, src["kind"], config.resolve(src))
    model = config.ROOT / cfg["model"]
    try:
        detect.init(model, cfg["imgsz"], cfg["conf"])
    except Exception as exc:
        print(f"detect: not started ({exc})", flush=True)
    follow.init(cfg)
    threading.Thread(target=_recall_gimbals, name="gimbal", daemon=True).start()


def main():
    host = os.environ.get("TURRET_HOST", "127.0.0.1")
    http_port = int(os.environ.get("TURRET_PORT", "8000"))
    link = commands.open_link()
    print(f"esp: {link or 'not connected'}", flush=True)
    for station, axes in commands.open_motors(cfg).items():
        for axis, motor in axes.items():
            print(f"{station} {axis}: {motor or 'not connected'}", flush=True)
    httpd = ThreadingHTTPServer((host, http_port), Handler)
    threading.Thread(target=httpd.serve_forever, name="http", daemon=True).start()
    print(f"hud: http://{host}:{http_port}/", flush=True)
    _open_configured()
    threading.Thread(target=_camera_loop, name="camera", daemon=True).start()
    threading.Thread(target=_detect_loop, name="detect", daemon=True).start()
    threading.Event().wait()


if __name__ == "__main__":
    main()
