"""Visual tracking for the main turret (camera rides on the gun).

Each detection is turned into a *world* angle: turret angle when the frame was captured plus
the target's angle off the image centre. Filtering in world angles (not pixels) means the
turret's own motion doesn't look like target motion.

The output is a *position* target per axis that the ESP32's motion planner reaches with smooth,
acceleration-limited moves. A fixed target can't be overshot, and a noisy estimate can't make the
turret reverse back and forth the way per-frame velocity commands did:
    target = predicted_target(now) + sign(v) * max(v^2 / (2 * accel), |v| * frame_dt)
The second term is the planner's braking distance at the target's speed v (at slow speeds, at
least one frame of target motion, so the turret doesn't arrive early and wait for the next frame). With the setpoint that
far ahead, the planner settles at exactly speed v with the turret on the target: no stop-and-go
between frames and no steady lead or lag. vmax is the axis limit for a still target (the planner
brakes on its own); for a moving one it is kept near the target's speed, plus catch_up_gain * error,
so the planner can't race ahead and wait.
"""
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


def pixel_to_angle(u: float, v: float, width: int, height: int,
                   hfov_deg: float, vfov_deg: float) -> Tuple[float, float]:
    """Angle of pixel (u, v) off the image centre: (+right, +down) in degrees (pinhole model)."""
    fx = (width / 2) / math.tan(math.radians(hfov_deg / 2))
    fy = (height / 2) / math.tan(math.radians(vfov_deg / 2))
    return (math.degrees(math.atan((u - width / 2) / fx)),
            math.degrees(math.atan((v - height / 2) / fy)))


class AlphaBeta:
    """Constant-velocity filter: smooths the angle and estimates its rate."""

    def __init__(self, alpha: float, beta: float) -> None:
        self.alpha, self.beta = alpha, beta
        self.reset()

    def reset(self) -> None:
        self.x: Optional[float] = None
        self.v = 0.0
        self.t = 0.0

    def update(self, z: float, t: float, weight: float = 1.0) -> None:
        """weight in (0, 1]: how much to trust this measurement (scales both gains)."""
        if self.x is None:
            self.x, self.v, self.t = z, 0.0, t
            return
        dt = t - self.t
        if dt <= 1e-4:
            return
        predicted = self.x + self.v * dt
        residual = z - predicted
        self.x = predicted + weight * self.alpha * residual
        self.v += weight * self.beta * residual / dt
        self.t = t

    def predict(self, t: float) -> float:
        return self.x + self.v * (t - self.t)


@dataclass
class TrackerConfig:
    hfov_deg: float
    vfov_deg: float
    pan_sign: float = 1.0    # +1 if a positive pan command turns the camera toward image right
    tilt_sign: float = 1.0   # +1 if a positive tilt command turns the camera toward image top
    pan_accel_dps2: float = 600.0   # must match AXIS_LIMITS in firmware config.h
    tilt_accel_dps2: float = 700.0
    lead_s: float = 0.0             # extra aim-ahead on top of the braking distance (usually 0)
    frame_dt: float = 1 / 30        # camera frame period
    catch_up_gain: float = 10.0     # moving target: extra deg/s of speed limit per degree behind
    moving_threshold_dps: float = 5.0  # slower estimates are treated as noise: still-target mode
    trust_rate_dps: float = 40.0    # measurements taken while the axis turns this fast get half weight
    alpha: float = 0.35
    beta: float = 0.03
    max_pan_dps: float = 180.0
    max_tilt_dps: float = 150.0
    deadband_deg: float = 0.3
    lost_timeout_s: float = 0.5
    on_target_deg: float = 1.0

    @classmethod
    def from_config(cls, cam: Dict[str, Any], trk: Dict[str, Any]) -> "TrackerConfig":
        keys = cls.__dataclass_fields__.keys()
        return cls(hfov_deg=cam["hfov_deg"], vfov_deg=cam["vfov_deg"],
                   **{k: v for k, v in trk.items() if k in keys})


@dataclass
class AxisCommand:
    target_deg: float
    vmax_dps: float


class TurretTracker:
    def __init__(self, cfg: TrackerConfig) -> None:
        self.cfg = cfg
        self.az = AlphaBeta(cfg.alpha, cfg.beta)
        self.el = AlphaBeta(cfg.alpha, cfg.beta)
        self.last_seen: Optional[float] = None
        self.error: Tuple[float, float] = (0.0, 0.0)  # (pan, tilt) degrees, for display
        self._last_target: List[Optional[float]] = [None, None]
        self.image_offset: Tuple[float, float] = (0.0, 0.0)  # latest target offset from centre, deg

    def reset(self) -> None:
        self.az.reset()
        self.el.reset()
        self.last_seen = None
        self.error = (0.0, 0.0)
        self._last_target = [None, None]

    def on_detection(self, u: float, v: float, width: int, height: int, t_frame: float,
                     pan_at_frame: float, tilt_at_frame: float,
                     pan_rate: float = 0.0, tilt_rate: float = 0.0) -> None:
        """pan/tilt_rate: axis speeds when the frame was taken. A timing error between camera and
        telemetry turns axis motion into a fake target shift of rate * error, so measurements taken
        while the axis is moving fast are trusted less. That keeps the turret from chasing its own
        motion when latency_s is off or the motors lag their commands."""
        dx, dy = pixel_to_angle(u, v, width, height, self.cfg.hfov_deg, self.cfg.vfov_deg)
        self.image_offset = (self.cfg.pan_sign * dx, -self.cfg.tilt_sign * dy)
        ref = self.cfg.trust_rate_dps
        self.az.update(pan_at_frame + self.cfg.pan_sign * dx, t_frame, ref / (ref + abs(pan_rate)))
        self.el.update(tilt_at_frame - self.cfg.tilt_sign * dy, t_frame, ref / (ref + abs(tilt_rate)))  # image y grows downward
        self.last_seen = t_frame

    def has_target(self, t_now: float) -> bool:
        return self.last_seen is not None and t_now - self.last_seen <= self.cfg.lost_timeout_s

    def self_chase_suspected(self, error_deg: float = 4.0, image_deg: float = 1.5) -> bool:
        """The camera says the target is near the centre but the estimate says the turret is far
        off: the turret's own motion is leaking into the estimate (latency_s wrong or motors lagging)."""
        return math.hypot(*self.error) > error_deg and math.hypot(*self.image_offset) < image_deg

    def on_target(self) -> bool:
        return math.hypot(*self.error) <= self.cfg.on_target_deg

    def command(self, t_now: float, pan_now: float,
                tilt_now: float) -> Optional[Tuple[AxisCommand, AxisCommand]]:
        """(pan, tilt) position targets, or None once the target is lost (caller holds position)."""
        if not self.has_target(t_now):
            if self.last_seen is not None:
                self.reset()
            return None
        pan_err = self.az.predict(t_now) - pan_now
        tilt_err = self.el.predict(t_now) - tilt_now
        self.error = (pan_err, tilt_err)
        c = self.cfg
        return (self._axis_command(0, self.az, pan_err, t_now, c.max_pan_dps, c.pan_accel_dps2),
                self._axis_command(1, self.el, tilt_err, t_now, c.max_tilt_dps, c.tilt_accel_dps2))

    def _axis_command(self, i: int, flt: AlphaBeta, err: float, t_now: float,
                      limit: float, accel: float) -> AxisCommand:
        v = max(-limit, min(limit, flt.v))
        moving = abs(v) >= self.cfg.moving_threshold_dps
        if moving:
            ahead = max(v * v / (2 * accel), abs(v) * self.cfg.frame_dt)
            target = flt.predict(t_now + self.cfg.lead_s) + math.copysign(ahead, v)
        else:
            # A small rate estimate is mostly measurement wobble; leading on it is what made the
            # turret chase its own motion. Aim at the smoothed position only.
            target = flt.x
        last = self._last_target[i]
        if not moving and last is not None and abs(target - last) < self.cfg.deadband_deg:
            target = last  # still target: ignore sub-deadband jitter so the axis settles, not twitches
        self._last_target[i] = target
        vmax = min(limit, 1.25 * abs(v) + self.cfg.catch_up_gain * abs(err)) if moving else limit
        return AxisCommand(target, max(vmax, 1.0))
