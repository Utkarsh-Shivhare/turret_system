"""Selected box -> pan/tilt speed. Same PD loop as laptop/tools/track.py (controller: pd)."""
import sys
import threading
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "laptop"))

from turret.simple_pd import PDConfig, PixelPD  # noqa: E402
from turret.tracking import pixel_to_angle  # noqa: E402

_FIELDS = ("kp", "ki", "kd", "deadband_deg", "max_dps")
_DEFAULT = {
    "pan_sign": 1.0,
    "tilt_sign": 1.0,
    "lost_timeout_s": 0.5,
    "on_target_deg": 1.0,
    "pan": {"kp": 2.51, "ki": 0.13, "kd": 0.10, "deadband_deg": 0.28, "max_dps": 116.0},
    "tilt": {"kp": 7.93, "ki": 0.67, "kd": 1.16, "deadband_deg": 0.49, "max_dps": 120.0},
}

_lock = threading.Lock()
_hfov, _vfov = 48.8, 28.6
_lost = 0.5
_on_target = 1.0
_pan_sign, _tilt_sign = 1.0, 1.0
_pan_cfg = PDConfig()
_tilt_cfg = PDConfig()
_ctl = {}
_meas = {}
_out = {}
_id = {}


def _fill(cfg, block):
    for key in _FIELDS:
        setattr(cfg, key, float(block[key]))


def _dump(cfg):
    return {key: round(float(getattr(cfg, key)), 2) for key in _FIELDS}


def _controller(station):
    ctl = _ctl.get(station)
    if ctl is None:
        ctl = PixelPD(_pan_cfg, _pan_sign, _tilt_sign, _lost, 1.0, tilt_cfg=_tilt_cfg)
        _ctl[station] = ctl
    return ctl


def init(cfg):
    track = cfg.get("track") or _DEFAULT
    global _hfov, _vfov
    _hfov = float(cfg.get("hfov", _hfov))
    _vfov = float(cfg.get("vfov", _vfov))
    set_gains(track)


def set_gains(track):
    global _lost, _on_target, _pan_sign, _tilt_sign
    with _lock:
        _fill(_pan_cfg, track.get("pan") or _DEFAULT["pan"])
        _fill(_tilt_cfg, track.get("tilt") or _DEFAULT["tilt"])
        _pan_sign = 1.0 if float(track.get("pan_sign", 1)) >= 0 else -1.0
        _tilt_sign = 1.0 if float(track.get("tilt_sign", 1)) >= 0 else -1.0
        _lost = float(track.get("lost_timeout_s", _DEFAULT["lost_timeout_s"]))
        on_target = float(track.get("on_target_deg", _DEFAULT["on_target_deg"]))
        _on_target = on_target
        for ctl in _ctl.values():
            ctl.pan_sign = _pan_sign
            ctl.tilt_sign = _tilt_sign
            ctl.lost_timeout_s = _lost
            ctl.on_target_deg = on_target
        for station in ("gunner", "commander"):
            _controller(station).on_target_deg = on_target


def gains():
    with _lock:
        return {
            "pan_sign": _pan_sign,
            "tilt_sign": _tilt_sign,
            "on_target_deg": round(_on_target, 2),
            "pan": _dump(_pan_cfg),
            "tilt": _dump(_tilt_cfg),
        }


def lost_s():
    return _lost


def reset(station):
    with _lock:
        if station in _ctl:
            _ctl[station].reset()
        _meas.pop(station, None)
        _out.pop(station, None)
        _id.pop(station, None)


def on_box(station, box, width, height, t_meas):
    """Speeds in deg/s that bring this box to the image centre. One update per detection time."""
    with _lock:
        if _meas.get(station) == t_meas and station in _out:
            return _out[station]
        ctl = _controller(station)
        if _id.get(station) != box["id"]:
            ctl.reset()
            _id[station] = box["id"]
        cx = (box["x"] + box["w"] / 2.0) * width
        cy = (box["y"] + box["h"] / 2.0) * height
        dx, dy = pixel_to_angle(cx, cy, width, height, _hfov, _vfov)
        speeds = ctl.update(dx, dy, float(t_meas))
        if ctl.on_target():
            ctl.pan.integral = 0.0
            ctl.tilt.integral = 0.0
            speeds = (0.0, 0.0)
        _meas[station] = t_meas
        _out[station] = speeds
        return speeds


def aim(station, now):
    with _lock:
        ctl = _ctl.get(station)
        if ctl is None or now - _meas.get(station, 0.0) > _lost:
            return None
        return {
            "pan": round(ctl.error[0], 2),
            "tilt": round(ctl.error[1], 2),
            "onTarget": ctl.on_target(),
        }
