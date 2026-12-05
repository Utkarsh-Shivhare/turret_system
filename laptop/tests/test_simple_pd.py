from turret.simple_pd import AxisPID, PDConfig, PixelPD


def simulate(kp, kd=0.1, delay_s=0.2, target=8.0, seconds=6.0, fps=30, accel=600.0):
    """Axis follows speed commands with an accel limit; the camera sees the angle delay_s late."""
    pid = AxisPID(PDConfig(kp=kp, kd=kd, deadband_deg=0.3, max_dps=60.0))
    pos, vel, history, trace = 0.0, 0.0, [], []
    delay_frames = round(delay_s * fps)
    dt, sub = 1 / fps, 20
    cmd = 0.0
    for i in range(int(seconds * fps)):
        history.append(pos)
        seen = history[max(0, i - delay_frames)]
        cmd = pid.update(target - seen, i * dt)
        for _ in range(sub):
            dv = max(-accel * dt / sub, min(accel * dt / sub, cmd - vel))
            vel += dv
            pos += vel * dt / sub
        trace.append(pos)
    return trace


def test_settles_without_runaway_at_default_gain():
    trace = simulate(kp=2.0)
    assert abs(trace[-1] - 8.0) < 0.5
    assert max(trace) < 8.0 * 1.25  # at most a small overshoot


def test_low_gain_does_not_overshoot():
    trace = simulate(kp=1.5)
    assert max(trace) <= 8.0 + 0.3


def test_too_high_gain_oscillates():
    trace = simulate(kp=9.0, kd=0.0, seconds=8.0)
    late = trace[len(trace) // 2:]
    assert max(late) - min(late) > 2.0  # still swinging: why kp must stay low with camera delay


def test_deadband_and_signs():
    pd = PixelPD(PDConfig(kp=2.0, kd=0.0, deadband_deg=0.5))
    assert pd.update(0.2, -0.2, 0.0) == (0.0, 0.0)          # inside deadband: stop
    vp, vt = pd.update(5.0, 3.0, 0.1)                        # right of and below centre
    assert vp > 0 and vt < 0                                 # pan right, tilt down
    assert pd.has_target(0.3) and not pd.has_target(1.0)
