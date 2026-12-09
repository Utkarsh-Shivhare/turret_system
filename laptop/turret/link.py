"""TurretLink: the laptop's only door to the ESP32.

Runs a reader thread (frames -> telemetry history) and a heartbeat thread that keeps the
ESP watchdog fed whenever no other command has been sent recently.
"""
import itertools
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Dict, Optional, Tuple

from . import protocol as p

log = logging.getLogger(__name__)


@dataclass
class LinkStats:
    tx_frames: int = 0
    rx_frames: int = 0
    telemetry_frames: int = 0
    crc_errors: int = 0
    dropped_bytes: int = 0


@dataclass
class PingResult:
    rtt_s: float
    esp_t_us: int
    host_t_mid: float  # host monotonic time at the middle of the round trip


class TurretLink:
    def __init__(self, port: Optional[str] = None, baud: int = 921600,
                 heartbeat_hz: float = 20.0, history_s: float = 5.0,
                 transport=None) -> None:
        """`transport` is anything with read(n), write(b), close(); defaults to pyserial."""
        self._port = port
        self._baud = baud
        self._transport = transport
        self._heartbeat_period = 1.0 / heartbeat_hz
        self._history: Deque[Tuple[float, p.Telemetry]] = deque(maxlen=max(1, int(history_s * 250)))
        self._decoder = p.FrameDecoder()
        self._tx_lock = threading.Lock()
        self._seq = itertools.count()
        self._last_tx = 0.0
        self._running = False
        self._threads = []
        self._telemetry_cv = threading.Condition()
        self._pending_pings: Dict[int, Tuple[float, threading.Event, list]] = {}
        self._ping_tokens = itertools.count(1)
        self.stats = LinkStats()
        self.heartbeat_enabled = True  # set False only to test the ESP watchdog
        self.on_log: Callable[[str], None] = lambda text: log.info("ESP: %s", text)

    # ---------- lifecycle ----------

    def open(self) -> "TurretLink":
        if self._transport is None:
            import serial  # imported here so unit tests run without pyserial
            self._transport = serial.Serial(self._port, self._baud, timeout=0.005)
        self._running = True
        for target, name in ((self._reader_loop, "link-reader"), (self._heartbeat_loop, "link-heartbeat")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        return self

    def close(self) -> None:
        if not self._running:
            return
        try:
            self.stop_all()
        except Exception:  # transport may already be gone
            pass
        self._running = False
        for t in self._threads:
            t.join(timeout=1.0)
        self._transport.close()

    def __enter__(self) -> "TurretLink":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------- commands ----------

    def heartbeat(self) -> None:
        self._send(p.Msg.HEARTBEAT)

    def set_velocity(self, axis: int, deg_per_s: float) -> None:
        self._send(p.Msg.SET_VEL, p.payload_set_vel(axis, deg_per_s))

    def set_position(self, axis: int, deg: float, vmax_dps: float) -> None:
        self._send(p.Msg.SET_POS, p.payload_set_pos(axis, deg, vmax_dps))

    def stop_all(self) -> None:
        self._send(p.Msg.STOP_ALL)

    def home(self, axis: int) -> None:
        self._send(p.Msg.HOME, p.payload_axis(axis))

    def enable(self, on: bool) -> None:
        self._send(p.Msg.ENABLE, p.payload_bool(on))

    def fire(self, ms: int) -> None:
        self._send(p.Msg.FIRE, p.payload_fire(ms))

    def flywheel(self, on: bool) -> None:
        self._send(p.Msg.FLYWHEEL, p.payload_bool(on))

    def laser(self, on: bool) -> None:
        self._send(p.Msg.LASER, p.payload_bool(on))

    def ping(self, timeout: float = 0.5) -> Optional[PingResult]:
        token = next(self._ping_tokens) & 0xFFFFFFFF
        done, box = threading.Event(), []
        t0 = time.monotonic()
        self._pending_pings[token] = (t0, done, box)
        self._send(p.Msg.PING, p.payload_ping(token))
        ok = done.wait(timeout)
        self._pending_pings.pop(token, None)
        if not ok:
            return None
        t1, pong = box[0]
        return PingResult(rtt_s=t1 - t0, esp_t_us=pong.t_us, host_t_mid=(t0 + t1) / 2)

    # ---------- telemetry ----------

    @property
    def latest(self) -> Optional[Tuple[float, p.Telemetry]]:
        """(host monotonic time received, Telemetry) or None before the first packet."""
        return self._history[-1] if self._history else None

    def history(self):
        """Snapshot of recent (host_time, Telemetry) pairs, oldest first."""
        return list(self._history)

    def angles_at(self, t: float) -> Optional[Tuple[float, ...]]:
        """All axis angles at host monotonic time t, linearly interpolated from telemetry.

        Used to know where the turret pointed when a camera frame was captured. Clamps to the
        oldest/newest sample outside the history window; None before any telemetry.
        """
        hist = self.history()
        if not hist:
            return None
        if t <= hist[0][0]:
            return hist[0][1].angles
        for (t0, a), (t1, b) in zip(hist, hist[1:]):
            if t0 <= t <= t1:
                f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
                return tuple(x + f * (y - x) for x, y in zip(a.angles, b.angles))
        return hist[-1][1].angles

    def wait_telemetry(self, timeout: float = 1.0) -> Optional[p.Telemetry]:
        with self._telemetry_cv:
            n = self.stats.telemetry_frames
            if not self._telemetry_cv.wait_for(lambda: self.stats.telemetry_frames > n, timeout):
                return None
        return self._history[-1][1]

    # ---------- internals ----------

    def _send(self, msg_id: int, payload: bytes = b"") -> None:
        frame = p.encode_frame(msg_id, next(self._seq), payload)
        with self._tx_lock:
            self._transport.write(frame)
            self._last_tx = time.monotonic()
            self.stats.tx_frames += 1

    def _port_gone(self, exc) -> bool:
        err = getattr(exc, "errno", None)
        text = str(exc).lower()
        if (
            err in (5, 6, 19)
            or "device not configured" in text
            or "no such device" in text
            or "input/output error" in text
        ):
            if self._running:
                log.error("serial unplugged: %s", exc)
            self._running = False
            return True
        return False

    def _heartbeat_loop(self) -> None:
        while self._running:
            if self.heartbeat_enabled and time.monotonic() - self._last_tx >= self._heartbeat_period:
                try:
                    self.heartbeat()
                except Exception as e:
                    if self._port_gone(e):
                        break
                    log.error("heartbeat failed: %s", e)
            time.sleep(self._heartbeat_period / 4)

    def _reader_loop(self) -> None:
        while self._running:
            try:
                data = self._transport.read(256)
            except Exception as e:
                if self._port_gone(e):
                    break
                log.error("serial read failed: %s", e)
                time.sleep(0.05)
                continue
            if not data:
                continue
            now = time.monotonic()
            for frame in self._decoder.feed(data):
                self._handle(frame, now)
            self.stats.crc_errors = self._decoder.crc_errors
            self.stats.dropped_bytes = self._decoder.dropped_bytes

    def _handle(self, frame: p.Frame, now: float) -> None:
        self.stats.rx_frames += 1
        msg = p.decode_message(frame)
        if isinstance(msg, p.Telemetry):
            with self._telemetry_cv:
                self._history.append((now, msg))
                self.stats.telemetry_frames += 1
                self._telemetry_cv.notify_all()
        elif isinstance(msg, p.Pong):
            pending = self._pending_pings.get(msg.token)
            if pending:
                pending[2].append((now, msg))
                pending[1].set()
        elif isinstance(msg, str):
            self.on_log(msg)
        else:
            log.warning("unknown or malformed frame id=0x%02X len=%d", frame.msg_id, len(frame.payload))
