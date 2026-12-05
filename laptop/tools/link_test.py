"""Bench test for the laptop <-> ESP32 link. Needs only the ESP32 on USB (axes are simulated).

Checks: ping round-trip time, telemetry rate, CRC errors, a velocity and a position move,
and the watchdog (stops sending heartbeats and watches the ESP trip).
"""
import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from turret import protocol as p  # noqa: E402
from turret.config import load_config  # noqa: E402
from turret.link import TurretLink  # noqa: E402


def main() -> int:
    cfg = load_config()["link"]
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=cfg["port"])
    args = ap.parse_args()

    link = TurretLink(args.port, cfg["baud"], cfg["heartbeat_hz"], cfg["telemetry_history_s"]).open()
    try:
        if link.wait_telemetry(timeout=2.0) is None:
            print("FAIL: no telemetry within 2 s (wrong port? firmware flashed?)")
            return 1

        rtts = [r.rtt_s * 1000 for r in (link.ping() for _ in range(50)) if r]
        print(f"ping: {len(rtts)}/50 ok, median {statistics.median(rtts):.2f} ms, max {max(rtts):.2f} ms")

        n0, t0 = link.stats.telemetry_frames, time.monotonic()
        time.sleep(2.0)
        rate = (link.stats.telemetry_frames - n0) / (time.monotonic() - t0)
        print(f"telemetry: {rate:.0f} Hz (expect ~200), crc errors {link.stats.crc_errors}, "
              f"dropped bytes {link.stats.dropped_bytes}")

        link.enable(True)
        link.set_velocity(p.Axis.SEARCH_PAN, 30.0)
        time.sleep(2.0)
        link.stop_all()
        time.sleep(0.5)
        print(f"search pan after 2 s at 30 deg/s: {link.latest[1].angles[0]:.1f} deg (expect ~60)")

        link.set_position(p.Axis.MAIN_TILT, 45.0, 90.0)
        time.sleep(1.5)
        print(f"main tilt after SET_POS 45: {link.latest[1].angles[3]:.2f} deg")

        link.set_velocity(p.Axis.MAIN_PAN, 60.0)
        link.heartbeat_enabled = False
        time.sleep(0.5)
        tel = link.latest[1]
        tripped = bool(tel.status & p.Status.WATCHDOG_TRIPPED)
        print(f"watchdog after 0.5 s silence: {'tripped OK' if tripped else 'FAIL: not tripped'}, "
              f"main pan rate {tel.rates[2]:.1f} deg/s (expect decelerating to 0)")
        link.heartbeat_enabled = True
        time.sleep(0.2)
        cleared = not (link.latest[1].status & p.Status.WATCHDOG_TRIPPED)
        print(f"watchdog after heartbeats resume: {'cleared OK' if cleared else 'FAIL: still tripped'}")
        return 0 if tripped and cleared else 1
    finally:
        link.close()


if __name__ == "__main__":
    sys.exit(main())
