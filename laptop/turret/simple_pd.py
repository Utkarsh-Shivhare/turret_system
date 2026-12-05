"""Simple visual servo: PID on the target's offset from the image centre -> axis speed.

    error  = target offset from centre, in degrees (pixel offset through the camera FOV)
    speed  = kp*error + ki*integral(error) + kd*d(error)/dt      (deg/s, sent as SET_VEL)

No telemetry, latency or exact gear ratios are needed: a wrong FOV or ratio only changes the
effective gain. The cost is lag on fast targets, because camera delay L caps how high kp can go:
    kp * L < 0.37  -> settles with no overshoot     (L = 0.2 s: kp < 1.8 /s)
    kp * L > 1.57  -> keeps oscillating             (L = 0.2 s: kp > 7.8 /s)
"""
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


@dataclass
class PDConfig:
    kp: float = 2.0             # deg/s of speed per degree of error
    ki: float = 0.0             # integral gain; only if it settles beside the target
    kd: float = 0.1             # damping; too high amplifies detection jitter
    deadband_deg: float = 0.5   # inside this the axis stops instead of twitching
    max_dps: float = 60.0
    d_smoothing: float = 0.5    # 0..1 low-pass on the derivative (higher = smoother)
    i_limit_dps: float = 20.0   # anti-windup: cap on the integral's contribution

    @classmethod
    def from_config(cls, d: Dict[str, Any]) -> "PDConfig":
        keys = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in d.items() if k in keys})

    @classmethod
    def pan_tilt_from_config(cls, pd: Dict[str, Any]) -> Tuple["PDConfig", "PDConfig"]:
        """Accepts either one shared block or separate `pan:` / `tilt:` blocks."""
        if "pan" in pd:
            return cls.from_config(pd["pan"]), cls.from_config(pd.get("tilt", pd["pan"]))
        return cls.from_config(pd), cls.from_config(pd)


class AxisPID:
    def __init__(self, cfg: PDConfig) -> None:
        self.cfg = cfg
        self.reset()

    def reset(self) -> None:
        self.prev_err: Optional[float] = None
        self.prev_t = 0.0
        self.deriv = 0.0
        self.integral = 0.0

    def update(self, err: float, t: float) -> float:
        c = self.cfg
        if self.prev_err is not None and t > self.prev_t:
            dt = t - self.prev_t
            raw = (err - self.prev_err) / dt
            self.deriv = c.d_smoothing * self.deriv + (1 - c.d_smoothing) * raw
            if c.ki > 0:
                self.integral += err * dt
                cap = c.i_limit_dps / c.ki
                self.integral = max(-cap, min(cap, self.integral))
        self.prev_err, self.prev_t = err, t
        if abs(err) < c.deadband_deg:
            self.integral = 0.0
            return 0.0
        out = c.kp * err + c.ki * self.integral + c.kd * self.deriv
        return max(-c.max_dps, min(c.max_dps, out))


class PixelPD:
    """Two AxisPIDs fed with the image offset; returns (pan, tilt) speeds in deg/s.

    Exposes has_target / on_target / error like TurretTracker so the app can show either."""

    def __init__(self, cfg: PDConfig, pan_sign: float = 1.0, tilt_sign: float = 1.0,
                 lost_timeout_s: float = 0.5, on_target_deg: float = 1.0,
                 tilt_cfg: Optional[PDConfig] = None) -> None:
        """cfg drives pan, tilt_cfg drives tilt (defaults to a copy of cfg). Editing the config objects
        at runtime changes the gains immediately, which is what the tuning sliders do."""
        self.pan = AxisPID(cfg)
        self.tilt = AxisPID(tilt_cfg if tilt_cfg is not None else PDConfig(**vars(cfg)))
        self.pan_sign, self.tilt_sign = pan_sign, tilt_sign
        self.lost_timeout_s, self.on_target_deg = lost_timeout_s, on_target_deg
        self.error: Tuple[float, float] = (0.0, 0.0)
        self.last_seen: Optional[float] = None

    def reset(self) -> None:
        self.pan.reset()
        self.tilt.reset()
        self.error = (0.0, 0.0)
        self.last_seen = None

    def has_target(self, t_now: float) -> bool:
        return self.last_seen is not None and t_now - self.last_seen <= self.lost_timeout_s

    def on_target(self) -> bool:
        return (self.error[0] ** 2 + self.error[1] ** 2) ** 0.5 <= self.on_target_deg

    def self_chase_suspected(self) -> bool:
        return False  # pure image feedback: there is no separate estimate to disagree with

    def update(self, dx_deg: float, dy_deg: float, t: float) -> Tuple[float, float]:
        """dx: +right of centre, dy: +below centre (degrees). Returns speeds that re-centre it."""
        e_pan = self.pan_sign * dx_deg
        e_tilt = -self.tilt_sign * dy_deg  # target below centre -> tilt down
        self.error = (e_pan, e_tilt)
        self.last_seen = t
        return self.pan.update(e_pan, t), self.tilt.update(e_tilt, t)
