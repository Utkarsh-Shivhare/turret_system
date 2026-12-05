import math

import pytest

from turret.detectors import Detection, pick_target
from turret.tracking import AlphaBeta, TrackerConfig, TurretTracker, pixel_to_angle

W, H, HFOV, VFOV = 1280, 720, 48.8, 28.6


def test_pixel_to_angle_centre_and_edges():
    assert pixel_to_angle(W / 2, H / 2, W, H, HFOV, VFOV) == pytest.approx((0.0, 0.0))
    dx, dy = pixel_to_angle(W, H, W, H, HFOV, VFOV)
    assert dx == pytest.approx(HFOV / 2) and dy == pytest.approx(VFOV / 2)
    dx, _ = pixel_to_angle(0, H / 2, W, H, HFOV, VFOV)
    assert dx == pytest.approx(-HFOV / 2)


def test_alpha_beta_learns_constant_rate():
    f = AlphaBeta(0.5, 0.1)
    for i in range(120):
        t = i / 30
        f.update(10.0 + 20.0 * t, t)
    assert f.v == pytest.approx(20.0, abs=0.2)
    assert f.predict(4.0 + 0.1) == pytest.approx(10.0 + 20.0 * 4.1, abs=0.3)


def angle_to_pixel(dx_deg, dy_deg):
    fx = (W / 2) / math.tan(math.radians(HFOV / 2))
    fy = (H / 2) / math.tan(math.radians(VFOV / 2))
    return W / 2 + fx * math.tan(math.radians(dx_deg)), H / 2 + fy * math.tan(math.radians(dy_deg))


class PlannerAxis:
    """Model of the ESP32 axis: trapezoidal move to the latest target, like FastAccelStepper."""

    def __init__(self, accel):
        self.pos, self.vel, self.target, self.vmax, self.accel = 0.0, 0.0, 0.0, 0.0, accel

    def step(self, dt):
        err = self.target - self.pos
        stop_dist = self.vel ** 2 / (2 * self.accel)
        if abs(err) < 1e-6 and abs(self.vel) < self.accel * dt:
            self.vel = 0.0
            return
        want = math.copysign(self.vmax, err) if abs(err) > stop_dist else 0.0
        if self.vel * err < 0:
            want = 0.0
        dv = max(-self.accel * dt, min(self.accel * dt, want - self.vel))
        self.vel += dv
        new_pos = self.pos + self.vel * dt
        if (self.target - self.pos) * (self.target - new_pos) <= 0:  # reached it within this tick
            new_pos, self.vel = self.target, 0.0
        self.pos = new_pos


def simulate(target_az, target_el, seconds=4.0, fps=30, latency_frames=3, accel=600.0,
             true_latency_frames=None, motor_tau=0.0):
    """Camera sees the scene `true_latency_frames` late but the tracker assumes `latency_frames`;
    the physical axis lags the commanded (reported) position by a first-order `motor_tau`.
    Returns final errors, the commanded-pan speed trace and the pan axis."""
    true_latency_frames = latency_frames if true_latency_frames is None else true_latency_frames
    trk = TurretTracker(TrackerConfig(hfov_deg=HFOV, vfov_deg=VFOV, max_pan_dps=150, max_tilt_dps=150,
                                      pan_accel_dps2=accel, tilt_accel_dps2=accel))
    pan, tilt = PlannerAxis(accel), PlannerAxis(accel)
    history, trace = [], []
    phys_pan, phys_tilt = 0.0, 0.0
    dt, sub = 1 / fps, 30
    for i in range(int(seconds * fps)):
        t = i * dt
        history.append((t, pan.pos, tilt.pos, phys_pan, phys_tilt))
        if i >= max(latency_frames, true_latency_frames):
            t_img, _, _, img_pan, img_tilt = history[i - true_latency_frames]  # what the camera saw
            t_cap, pan_c, tilt_c, _, _ = history[i - latency_frames]           # what the tracker assumes
            u, v = angle_to_pixel(target_az(t_img) - img_pan, -(target_el(t_img) - img_tilt))
            if 0 <= u <= W and 0 <= v <= H:
                rate_p = (pan_c - history[i - latency_frames - 1][1]) * fps
                rate_t = (tilt_c - history[i - latency_frames - 1][2]) * fps
                trk.on_detection(u, v, W, H, t_cap, pan_c, tilt_c, rate_p, rate_t)
        cmd = trk.command(t, pan.pos, tilt.pos)
        if cmd is not None:
            pan.target, pan.vmax = cmd[0].target_deg, cmd[0].vmax_dps
            tilt.target, tilt.vmax = cmd[1].target_deg, cmd[1].vmax_dps
        for _ in range(sub):
            pan.step(dt / sub)
            tilt.step(dt / sub)
            k = 1.0 if motor_tau <= 0 else (dt / sub) / motor_tau
            phys_pan += k * (pan.pos - phys_pan)
            phys_tilt += k * (tilt.pos - phys_tilt)
            trace.append(pan.vel)
    t_end = seconds - dt
    return target_az(t_end) - phys_pan, target_el(t_end) - phys_tilt, trace, pan


def test_static_target_no_overshoot_no_reversal():
    err_az, err_el, trace, pan = simulate(lambda t: 8.0, lambda t: -5.0)
    assert abs(err_az) < 0.3 and abs(err_el) < 0.3
    assert min(trace) > -0.5  # pan never turned back: no overshoot-and-return
    assert pan.pos <= 8.0 + 0.3


def test_follows_moving_target():
    err_az, err_el, trace, _ = simulate(lambda t: 5.0 + 20.0 * t, lambda t: 3.0 + 5.0 * t, seconds=5.0)
    assert abs(err_az) < 0.75 and abs(err_el) < 0.75
    late = trace[len(trace) // 2:]
    assert min(late) > 0  # steady chase: no stop-and-go pauses once locked on


def test_still_target_settles_despite_wrong_latency_and_motor_lag():
    # Camera really 5 frames late but tracker assumes 3 (66 ms off); motors lag commands by 60 ms.
    # Larger timing errors are not recoverable by filtering: measure latency_s with the k key.
    err_az, err_el, trace, _ = simulate(lambda t: 6.0, lambda t: 4.0, seconds=5.0,
                                        true_latency_frames=5, motor_tau=0.06)
    assert abs(err_az) < 0.5 and abs(err_el) < 0.5
    last_second = trace[-900:]
    assert max(abs(v) for v in last_second) < 0.5  # settled: no sustained shaking


def test_lost_target_returns_none():
    trk = TurretTracker(TrackerConfig(hfov_deg=HFOV, vfov_deg=VFOV, lost_timeout_s=0.5))
    trk.on_detection(W * 0.75, H / 2, W, H, 0.0, 0.0, 0.0)
    cmd = trk.command(0.1, 0.0, 0.0)
    assert cmd is not None and cmd[0].target_deg > 0  # target right of centre -> positive pan
    assert trk.command(1.0, 0.0, 0.0) is None
    assert not trk.has_target(1.0)


def test_pick_target_ignores_small_fragments():
    big = Detection(500, 300, 60, 120, 0.9)
    bangle = Detection(520, 420, 14, 10, 0.8)
    assert pick_target([bangle, big], prev=Detection(522, 418, 14, 10, 0.8)) is big


def test_pick_target_keeps_lock_on_nearest():
    prev = Detection(100, 100, 20, 20, 0.9)
    near = Detection(110, 105, 20, 20, 0.5)
    far = Detection(900, 600, 40, 40, 0.95)
    assert pick_target([far, near], prev) is near
    assert pick_target([far, near], None) is far
