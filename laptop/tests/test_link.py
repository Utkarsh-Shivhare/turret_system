"""TurretLink against an in-memory fake ESP (no serial port needed)."""
import struct
import threading
import time

from turret import protocol as p
from turret.link import TurretLink


class FakeEsp:
    """Transport that decodes laptop frames and answers like the firmware would."""

    def __init__(self):
        self._rx = bytearray()
        self._lock = threading.Lock()
        self._dec = p.FrameDecoder()
        self._seq = 0
        self.received = []  # (msg_id, payload)

    def write(self, data):
        for f in self._dec.feed(data):
            self.received.append((f.msg_id, f.payload))
            if f.msg_id == p.Msg.PING:
                (token,) = struct.unpack("<I", f.payload)
                self._emit(p.Msg.PONG, p.pack_pong(p.Pong(token=token, t_us=5_000_000)))

    def emit_telemetry(self, t_us, angles):
        t = p.Telemetry(t_us=t_us, angles=angles, rates=(0.0,) * 4,
                        status=p.Status.SIMULATED_AXES, last_rx_seq=0)
        self._emit(p.Msg.TELEMETRY, p.pack_telemetry(t))

    def _emit(self, msg_id, payload):
        with self._lock:
            self._rx += p.encode_frame(msg_id, self._seq, payload)
            self._seq += 1

    def read(self, n):
        with self._lock:
            out = bytes(self._rx[:n])
            del self._rx[:n]
        if not out:
            time.sleep(0.001)
        return out

    def close(self):
        pass

    def ids(self):
        return [m for m, _ in self.received]


def test_commands_are_encoded():
    esp = FakeEsp()
    with TurretLink(transport=esp, heartbeat_hz=1000) as link:
        link.enable(True)
        link.set_velocity(p.Axis.MAIN_PAN, 30.0)
        link.set_position(p.Axis.MAIN_TILT, 10.0, 90.0)
        link.fire(250)
        link.laser(True)
    assert (p.Msg.SET_VEL, p.payload_set_vel(2, 30.0)) in esp.received
    assert (p.Msg.SET_POS, p.payload_set_pos(3, 10.0, 90.0)) in esp.received
    assert (p.Msg.FIRE, p.payload_fire(250)) in esp.received
    assert esp.ids()[-1] == p.Msg.STOP_ALL  # close() stops the turret


def test_heartbeat_sent_when_idle():
    esp = FakeEsp()
    with TurretLink(transport=esp, heartbeat_hz=50):
        time.sleep(0.25)
    assert esp.ids().count(p.Msg.HEARTBEAT) >= 8


def test_ping_roundtrip():
    esp = FakeEsp()
    with TurretLink(transport=esp) as link:
        r = link.ping(timeout=1.0)
    assert r is not None and r.esp_t_us == 5_000_000 and r.rtt_s < 0.5


def test_telemetry_history():
    esp = FakeEsp()
    with TurretLink(transport=esp) as link:
        for i in range(5):
            esp.emit_telemetry(1000 * i, (float(i), 0.0, 0.0, 0.0))
        deadline = time.monotonic() + 1.0
        while link.stats.telemetry_frames < 5 and time.monotonic() < deadline:
            time.sleep(0.01)
        hist = link.history()
    assert [t.angles[0] for _, t in hist] == [0.0, 1.0, 2.0, 3.0, 4.0]
    assert link.latest[1].t_us == 4000
