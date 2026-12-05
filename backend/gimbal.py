"""Point an IP-camera gimbal. Skydroid C12 speaks TOP over UDP port 5000.

Checked on the live camera. Pitch follows the number: down is negative.
Yaw is reversed on this mount, so a positive pan is sent as a negative yaw
and the view moves to the right. The angle byte is degrees times 100,
and the speed byte is 0x10, the same value the Skydroid control app sends.
"""
import socket
import threading
import time

PAN = (-90.0, 90.0)
TILT = (-90.0, 10.0)
_lock = threading.Lock()
_socks = {}


def _clamp(value, bounds):
    return max(bounds[0], min(bounds[1], float(value)))


def _packet(cmd, degrees):
    raw = int(round(float(degrees) * 100)) & 0xFFFF
    body = f"#TPUG6w{cmd}{raw:04X}10"
    return body + f"{sum(body.encode()) & 0xFF:02X}"


def _local_ip(host):
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((host, 5000))
        return probe.getsockname()[0]
    except OSError:
        return "0.0.0.0"
    finally:
        probe.close()


def _udp(host):
    ip = _local_ip(host)
    sock = _socks.get(ip)
    if sock is not None:
        return sock
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((ip, 5000))
    except OSError:
        sock.bind((ip, 0))
    _socks[ip] = sock
    return sock


def _text(body):
    return body + f"{sum(body.encode()) & 0xFF:02X}"


def mode(host, port, follow):
    """Follow keeps a fixed angle to the mount. Lock holds the aim in space.

    Topotek SIP, the protocol this C12 speaks: PTZ 07 is 跟随, PTZ 06 is 锁头.
    In follow, pan or tilt of the mount carries the view. In lock, the gimbal
    moves its own axes the other way so the picture stays on the same point.
    """
    packet = _text("#TPUG2wPTZ07" if follow else "#TPUG2wPTZ06")
    with _lock:
        sock = _udp(host)
        for _ in range(3):
            sock.sendto(packet.encode(), (host, int(port)))
            time.sleep(0.04)


def _sensor(sensor):
    return "1" if str(sensor).lower() == "ir" else "0"


def _send(host, port, packet, times=3):
    with _lock:
        sock = _udp(host)
        for _ in range(times):
            sock.sendto(packet.encode(), (host, int(port)))
            time.sleep(0.04)


def zoom(host, port, direction, sensor="eo"):
    """One digital-zoom step. C12 accepts DZM: 0A zooms in, 0B zooms out, 0.5x each."""
    step = "0A" if direction == "in" else "0B"
    _send(host, port, _text(f"#TPUD3wDZM{_sensor(sensor)}{step}"))


def zoom_steps(host, port, steps, sensor="eo"):
    """Move digital zoom by half-steps. Same DZM packet the C12 already accepts."""
    steps = int(steps)
    if steps == 0:
        return 0
    steps = max(-58, min(58, steps))
    packet = _text(f"#TPUD3wDZM{_sensor(sensor)}{'0A' if steps > 0 else '0B'}")
    repeats = 3 if abs(steps) == 1 else 1
    with _lock:
        sock = _udp(host)
        for _ in range(abs(steps)):
            for _repeat in range(repeats):
                sock.sendto(packet.encode(), (host, int(port)))
                time.sleep(0.04)
    return steps


def move(host, port, pan, tilt):
    pan = round(_clamp(pan, PAN), 2)
    tilt = round(_clamp(tilt, TILT), 2)
    packets = (_packet("GAY", -pan), _packet("GAP", tilt))
    with _lock:
        sock = _udp(host)
        for packet in packets:
            for _ in range(3):
                sock.sendto(packet.encode(), (host, int(port)))
                time.sleep(0.04)
            time.sleep(0.06)
    return pan, tilt
