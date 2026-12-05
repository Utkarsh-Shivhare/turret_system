"""Main-turret visual tracking: camera on the gun -> detector -> tracker -> ESP32 velocity commands.

Keys (click the video window first):
  space  start / stop tracking         f  fire (only while ON TARGET)
  a / d  jog pan  -/+                  w / s  jog tilt up / down
  c      go to pan 0, tilt 0           z  zero both axes at the current pose
  m      show detector mask (colour)   q  quit (stops the turret)
  k      measure camera latency (tracking OFF, hold the target still in view)
  v      save tuning-window gains into config.yaml (with --tune)
  click  on the object: colour detector retunes to its colour (prints values for config.yaml)

  python tools/track.py --port /dev/cu.usbmodemXXXX
  python tools/track.py --no-turret        # camera + detector only, for tuning
  python tools/track.py --log run1.csv     # also write one CSV row per frame for analysis
  python tools/track.py --tune             # PID sliders + live error plot (controller: pd)
"""
import argparse
import csv
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from turret import protocol as p  # noqa: E402
from turret.camera import ThreadedCamera  # noqa: E402
from turret.config import DEFAULT_PATH, load_config  # noqa: E402
from turret.detectors import ColorDetector, make_detector, pick_target  # noqa: E402
from turret.link import TurretLink  # noqa: E402
from turret.simple_pd import PDConfig, PixelPD  # noqa: E402
from turret.tuning_ui import TuningUI  # noqa: E402
from turret.tracking import TrackerConfig, TurretTracker, pixel_to_angle  # noqa: E402

PAN, TILT = p.Axis.MAIN_PAN, p.Axis.MAIN_TILT
GREEN, RED, YELLOW, WHITE = (0, 220, 0), (0, 0, 255), (0, 220, 255), (255, 255, 255)


def draw(frame, target, tracker, tracking, angles, fps, show_mask, detector):
    if show_mask and isinstance(detector, ColorDetector) and detector.last_mask is not None:
        frame = cv2.cvtColor(detector.last_mask, cv2.COLOR_GRAY2BGR)
    h, w = frame.shape[:2]
    locked = tracking and tracker.has_target(time.monotonic())
    on_target = locked and tracker.on_target()
    cross = GREEN if on_target else (YELLOW if locked else WHITE)
    cv2.line(frame, (w // 2 - 25, h // 2), (w // 2 + 25, h // 2), cross, 2)
    cv2.line(frame, (w // 2, h // 2 - 25), (w // 2, h // 2 + 25), cross, 2)
    if target is not None:
        x0, y0 = int(target.cx - target.w / 2), int(target.cy - target.h / 2)
        cv2.rectangle(frame, (x0, y0), (int(x0 + target.w), int(y0 + target.h)), RED, 2)
        cv2.putText(frame, f"{target.label} {target.conf:.2f}", (x0, max(15, y0 - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, RED, 1)
    state = "ON TARGET" if on_target else ("TRACKING" if locked else ("SEARCHING" if tracking else "IDLE"))
    lines = [f"{state}   fps {fps:.0f}"]
    if angles is not None:
        lines.append(f"pan {angles[PAN]:7.2f}  tilt {angles[TILT]:6.2f} deg")
    if locked:
        lines.append(f"err pan {tracker.error[0]:+6.2f}  tilt {tracker.error[1]:+6.2f} deg")
    for i, text in enumerate(lines):
        cv2.putText(frame, text, (10, 25 + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, cross, 2)
    return frame


def measure_latency(camera, detector, link, cam_cfg, axis, sign, amp_deg=4.0, log_path=None):
    """Swing one axis +-amp while a still target is in view, then find the delay tau that makes
    axis(t_frame - tau) + target_offset(t_frame) most constant: the target isn't moving, so with the
    right delay the computed world angle stays still. tau includes camera delay and motor lag."""
    start = link.latest[1].angles[axis]
    plan = [(0.0, start + amp_deg), (1.2, start - amp_deg), (2.4, start)]
    samples, step, last_id = [], 0, -1
    t0 = time.monotonic()
    while time.monotonic() - t0 < 3.6:
        if step < len(plan) and time.monotonic() - t0 >= plan[step][0]:
            link.set_position(axis, plan[step][1], 40.0)
            step += 1
        frame, t_read, frame_id = camera.latest()
        cv2.waitKey(1)
        if frame is None or frame_id == last_id:
            time.sleep(0.002)
            continue
        last_id = frame_id
        dets = detector.detect(frame)
        if dets:
            h, w = frame.shape[:2]
            dx, dy = pixel_to_angle(dets[0].cx, dets[0].cy, w, h, cam_cfg["hfov_deg"], cam_cfg["vfov_deg"])
            samples.append((t_read, dx if axis == PAN else -dy))  # tilt: image y grows downward
    if len(samples) < 40:
        return None
    hist = link.history()
    th = np.array([t for t, _ in hist])
    ang = np.array([tel.angles[axis] for _, tel in hist])
    ts = np.array([t for t, _ in samples])
    x = sign * np.array([d for _, d in samples])
    # world = axis(t - tau) + scale * offset should be constant. scale != 1 means the image angles
    # and the axis angles disagree in size: wrong camera FOV in config, or (pan) wrong gear ratio.
    best = None
    for tau in np.arange(0.0, 0.5, 0.005):
        y = np.interp(ts - tau, th, ang)
        scale = -np.cov(y, x)[0, 1] / max(np.var(x), 1e-9)
        res = np.std(y + scale * x)
        if best is None or res < best[2]:
            best = (tau, scale, res, y)
    tau, scale, res, y = best
    if log_path:
        with open(log_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t_read", "offset_deg", "axis_deg_at_tau"])
            w.writerows(zip(ts, x, y))
    return tau, scale, res


def main() -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=cfg["link"]["port"])
    ap.add_argument("--no-turret", action="store_true", help="vision only, no ESP32")
    ap.add_argument("--log", help="CSV file: one row per frame (detections, angles, commands)")
    ap.add_argument("--tune", action="store_true", help="PID tuning sliders + live error plot (controller: pd)")
    args = ap.parse_args()

    cam_cfg, trk_cfg = cfg["camera"], cfg["tracking"]
    camera = ThreadedCamera(cam_cfg["index"], cam_cfg["width"], cam_cfg["height"], cam_cfg["fps"])
    detector = make_detector(cfg["detector"])
    mode = trk_cfg.get("controller", "pd")
    if mode == "pd":
        pan_pd, tilt_pd = PDConfig.pan_tilt_from_config(trk_cfg.get("pd", {}))
        tracker = PixelPD(pan_pd, trk_cfg["pan_sign"], trk_cfg["tilt_sign"],
                          trk_cfg["lost_timeout_s"], trk_cfg["on_target_deg"], tilt_cfg=tilt_pd)
    else:
        tracker = TurretTracker(TrackerConfig.from_config(cam_cfg, trk_cfg))
    print(f"controller: {mode}")
    ui = None
    if args.tune:
        if mode == "pd":
            ui = TuningUI(pan_pd, tilt_pd)
        else:
            print("--tune only works with controller: pd")
    link = None
    if not args.no_turret:
        lc = cfg["link"]
        link = TurretLink(args.port, lc["baud"], lc["heartbeat_hz"], lc["telemetry_history_s"]).open()
        if link.wait_telemetry(2.0) is None:
            print("no telemetry from the ESP32: wrong port or firmware not flashed")
            return 1
        link.enable(True)

    tracking, show_mask, holding = False, False, False
    log_file = open(args.log, "w", newline="") if args.log else None
    log = csv.writer(log_file) if log_file else None
    if log:
        log.writerow(["t_read", "t_frame", "tracking", "u", "v", "img_dx", "img_dy", "pan_frame", "tilt_frame",
                      "pan_now", "tilt_now", "est_az", "est_el", "est_v_az", "est_v_el",
                      "cmd_pan", "cmd_tilt", "vmax_pan", "vmax_tilt"])
    clicks = []
    cv2.namedWindow("turret")
    cv2.setMouseCallback("turret", lambda ev, x, y, *_: clicks.append((x, y)) if ev == cv2.EVENT_LBUTTONDOWN else None)
    target, last_id, fps, t_fps, n_fps = None, -1, 0.0, time.monotonic(), 0
    jog = trk_cfg["jog_deg"]
    try:
        while True:
            frame, t_read, frame_id = camera.latest()
            if frame is None or frame_id == last_id:
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
                continue
            last_id = frame_id
            t_frame = t_read - cam_cfg["latency_s"]
            h, w = frame.shape[:2]

            if clicks and isinstance(detector, ColorDetector):
                detector.pick_color(frame, *clicks.pop())
                print(f"colour picked: hsv_lower: {detector.lower.tolist()}  hsv_upper: {detector.upper.tolist()}")
            clicks.clear()
            target = pick_target(detector.detect(frame), target)
            # --no-turret: pretend the turret is fixed at 0 deg so lock state and aim error still show
            angles_frame = link.angles_at(t_frame) if link else (0.0,) * p.NUM_AXES
            pd_speeds = None
            if ui:
                ui.poll()
            if mode == "pd" and tracking:
                if target is not None:
                    dx, dy = pixel_to_angle(target.cx, target.cy, w, h, cam_cfg["hfov_deg"], cam_cfg["vfov_deg"])
                    pd_speeds = tracker.update(dx, dy, t_read)
                else:
                    pd_speeds = (0.0, 0.0)  # never keep driving blind: a speed command runs until replaced
                if link:
                    link.set_velocity(PAN, pd_speeds[0])
                    link.set_velocity(TILT, pd_speeds[1])
            elif tracking and target is not None and angles_frame is not None:
                tracker.on_detection(target.cx, target.cy, w, h, t_frame, angles_frame[PAN], angles_frame[TILT])

            if link:
                angles_now = link.latest[1].angles if link.latest else None
            else:
                angles_now = (0.0,) * p.NUM_AXES
            cmd = None
            if mode != "pd" and tracking and angles_now is not None:
                cmd = tracker.command(time.monotonic(), angles_now[PAN], angles_now[TILT])
            if log and angles_now is not None:
                if mode == "pd":
                    est = ("",) * 4
                    c = (*pd_speeds, "", "") if pd_speeds else ("",) * 4  # cmd_* = speeds in deg/s
                else:
                    est = (tracker.az.x, tracker.el.x, tracker.az.v, tracker.el.v) if tracker.az.x is not None else ("",) * 4
                    c = (cmd[0].target_deg, cmd[1].target_deg, cmd[0].vmax_dps, cmd[1].vmax_dps) if cmd else ("",) * 4
                tgt = (target.cx, target.cy, *pixel_to_angle(target.cx, target.cy, w, h, cam_cfg["hfov_deg"],
                                                             cam_cfg["vfov_deg"])) if target else ("",) * 4
                log.writerow([f"{t_read:.4f}", f"{t_frame:.4f}", int(tracking), *tgt, angles_frame[PAN],
                              angles_frame[TILT], angles_now[PAN], angles_now[TILT], *est, *c])
            if mode != "pd" and tracking and angles_now is not None:
                if link and cmd is not None:
                    link.set_position(PAN, cmd[0].target_deg, cmd[0].vmax_dps)
                    link.set_position(TILT, cmd[1].target_deg, cmd[1].vmax_dps)
                    holding = False
                elif link and cmd is None and not holding:
                    link.stop_all()  # target lost: decelerate and hold where we are
                    holding = True

            if ui:
                speeds = pd_speeds or (0.0, 0.0)
                ui.push(*tracker.error, *speeds) if tracking else ui.push(0.0, 0.0, 0.0, 0.0)
                ui.render()

            n_fps += 1
            if time.monotonic() - t_fps >= 1.0:
                fps, n_fps, t_fps = n_fps / (time.monotonic() - t_fps), 0, time.monotonic()
                locked = tracking and tracker.has_target(time.monotonic())
                seen = f"target at ({target.cx:.0f},{target.cy:.0f}) {target.w:.0f}x{target.h:.0f}px" if target else "no target"
                err = f" | err pan {tracker.error[0]:+.2f} tilt {tracker.error[1]:+.2f} deg" if locked else ""
                state = ("ON TARGET" if tracker.on_target() else "TRACKING") if locked else ("SEARCHING" if tracking else "IDLE")
                print(f"fps {fps:4.1f} | {state:9s} | {seen}{err}")
                if locked and tracker.self_chase_suspected():
                    print("  WARNING: target is centred in the image but the estimate is far off: the turret is "
                          "chasing its own motion. Stop tracking, press k to measure latency_s.")
            cv2.imshow("turret", draw(frame.copy(), target, tracker, tracking, angles_now, fps, show_mask, detector))

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord(" "):
                tracking = not tracking
                tracker.reset()
                if link and not tracking:
                    link.stop_all()
                print("tracking", "ON" if tracking else "OFF")
            elif link and key == ord("k") and not tracking:
                print("measuring latency: keep the target still and in view (pan, then tilt) ...")
                results = {}
                for name, axis, sign in (("pan", PAN, trk_cfg["pan_sign"]), ("tilt", TILT, trk_cfg["tilt_sign"])):
                    r = measure_latency(camera, detector, link, cam_cfg, axis, sign, log_path=f"latency_{name}.csv")
                    if r is None:
                        print(f"  {name}: not enough detections, keep the target visible and try again")
                    else:
                        results[name] = r
                        print(f"  {name}: delay {r[0] * 1000:.0f} ms | scale {r[1]:.2f} (1.00 = image and axis "
                              f"angles agree) | residual {r[2]:.2f} deg (under ~0.3 = clean) | latency_{name}.csv")
                if "tilt" in results and abs(results["tilt"][1] - 1) > 0.1:
                    st = results["tilt"][1]
                    if 0.7 <= st <= 1.6:
                        print(f"  -> camera FOV looks off by x{st:.2f}: try hfov_deg {cam_cfg['hfov_deg'] * st:.1f}, "
                              f"vfov_deg {cam_cfg['vfov_deg'] * st:.1f} (tilt gear ratio assumed right)")
                    else:
                        print(f"  -> scale x{st:.2f} is too far off to be the camera FOV: the turret is not turning "
                              "as far as commanded. Check gear ratios, MKS MStep, belt tension and pulley grub screws.")
                if any(r[2] > 0.3 for r in results.values()):
                    print("  -> residual above 0.3 deg: motion is being lost (belt slack, slipping pulley, backlash). "
                          "Fix the mechanics before tuning tracking; see latency_*.csv for the raw samples.")
                tilt_ok = "tilt" in results and results["tilt"][2] <= 0.3 and 0.7 <= results["tilt"][1] <= 1.6
                if "pan" in results and tilt_ok:  # tilt is only a valid reference once it measures clean
                    ratio = results["pan"][1] / results["tilt"][1]
                    if abs(ratio - 1) > 0.1:
                        print(f"  -> pan disagrees with tilt by x{ratio:.2f}: PAN_GEAR_RATIO in firmware config.h "
                              f"is probably off; try {ratio:.2f} x its current value")
                if results:
                    tau = max(r[0] for r in results.values())
                    cam_cfg["latency_s"] = float(tau)
                    print(f"latency: using {tau * 1000:.0f} ms now; put camera.latency_s: {tau:.3f} in config.yaml")
            elif ui and key == ord("v"):
                ui.save(DEFAULT_PATH)
                print("gains saved to config.yaml:\n" + ui.yaml_block())
            elif key == ord("m"):
                show_mask = not show_mask
            elif link and not tracking and angles_now is not None and key in map(ord, "adws"):
                dp = {ord("a"): (-jog, 0), ord("d"): (jog, 0), ord("w"): (0, jog), ord("s"): (0, -jog)}[key]
                link.set_position(PAN, angles_now[PAN] + dp[0], 60.0)
                link.set_position(TILT, angles_now[TILT] + dp[1], 60.0)
            elif link and key == ord("c") and not tracking:
                link.set_position(PAN, 0.0, 60.0)
                link.set_position(TILT, 0.0, 60.0)
            elif link and key == ord("z") and not tracking:
                link.home(PAN)
                link.home(TILT)
                print("axes zeroed at current pose")
            elif link and key == ord("f"):
                if tracking and tracker.has_target(time.monotonic()) and tracker.on_target():
                    link.fire(trk_cfg["fire_ms"])
                    print("FIRE")
                else:
                    print("not firing: no target lock")
    finally:
        if link:
            link.close()  # sends STOP_ALL
        camera.close()
        if log_file:
            log_file.close()
            print(f"log written to {args.log}")
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
