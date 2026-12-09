"""ESP calls. Each function writes the value and, when the board is connected, sends it.

Gunner is main pan/tilt. Commander is search pan/tilt.
On the Mac, gunner pan is the PORT4 R6L and gunner tilt is the PORT3 R6L.
The board has no roll axis: the HUD tilt stick is tilt (pitch), the pan stick is pan.
"""
import glob
import sys
import threading
import time
from pathlib import Path

from backend import follow, pan_motor

_lock = threading.Lock()
MANUAL_HOLD = 0.15
# The HUD stick sends one degree step every 30 ms, so the rate is that step / 0.03.
STICK_DT = 0.03
# Commander steps on the gunner turret outrank the gunner's own stick while this is fresh.
OVERRIDE_HOLD = 0.5
_ROOT = Path(__file__).resolve().parents[1]
_link = None

angles = {"gunner": {"pan": 0.0, "tilt": 0.0}, "commander": {"pan": 0.0, "tilt": 0.0}}
limits = {
    "gunner": {"minPan": -120, "maxPan": 120, "minTilt": -20, "maxTilt": 55},
    "commander": {"minPan": -180, "maxPan": 180, "minTilt": -15, "maxTilt": 65},
}
_manual_at = {"gunner": 0.0, "commander": 0.0}
_override_at = {"gunner": 0.0}
_cmd_seq = {"gunner": 0, "commander": 0}
_hold = {"gunner": (0.0, 0.0), "commander": (0.0, 0.0)}
_integ_at = {"gunner": 0.0, "commander": 0.0}
_sent = {"gunner": None, "commander": None}
_sent_at = {"gunner": 0.0, "commander": 0.0}
ai = {"gunner": True, "commander": True}
trace = {"gunner": False, "commander": False}
locked = {"gunner": None, "commander": None}
sensor = {"gunner": "EO", "commander": "EO"}
estop = False
safety = False
fire = False
ammo = 250
_acc = 0.0


def _clamp(station, pan, tilt):
    lim = limits[station]
    return (
        max(lim["minPan"], min(lim["maxPan"], pan)),
        max(lim["minTilt"], min(lim["maxTilt"], tilt)),
    )


def _telemetry(station):
    link = _link
    if link is None or link.latest is None:
        return None
    stamp, tel = link.latest
    if time.monotonic() - stamp > 0.4:
        return None
    ang = tel.angles
    if station == "gunner":
        return float(ang[2]), float(ang[3])
    return float(ang[0]), float(ang[1])


def _commander_owns_gunner(now=None):
    now = time.monotonic() if now is None else now
    return now - _override_at["gunner"] < OVERRIDE_HOLD


def add(station, dpan, dtilt, manual, by=None, seq=None):
    """Joystick step. A manual command turns auto-trace off and the stick owns the axes.

    A commander step on the gunner turret is the one that counts. Gunner steps are
    dropped until the commander stick has been idle for OVERRIDE_HOLD.
    An older seq than the one already applied is dropped, so a late packet cannot
    replay motion after the stick has moved on.
    """
    if seq is not None:
        try:
            seq = int(seq)
        except (TypeError, ValueError):
            seq = None
    if seq is not None:
        with _lock:
            if seq <= _cmd_seq[station]:
                return
            _cmd_seq[station] = seq
    commander = station == "gunner" and by == "commander"
    release = False
    if manual:
        with _lock:
            if station == "gunner" and not commander and _commander_owns_gunner():
                return
            release = trace[station]
        if release:
            tel = _telemetry(station)
            if tel is not None:
                with _lock:
                    if station == "gunner" and not commander and _commander_owns_gunner():
                        return
                    if not pan_motor.connected(station):
                        angles[station]["pan"] = round(tel[0], 2)
                    if not pan_motor.tilt_connected(station):
                        angles[station]["tilt"] = round(tel[1], 2)
    with _lock:
        if estop:
            return
        if station == "gunner" and not commander and _commander_owns_gunner():
            return
        if manual:
            _manual_at[station] = time.monotonic()
            trace[station] = False
            if commander:
                _override_at["gunner"] = time.monotonic()
        elif not trace[station] or time.monotonic() - _manual_at[station] < MANUAL_HOLD:
            return
        old_pan = angles[station]["pan"]
        old_tilt = angles[station]["tilt"]
        pan, tilt = _clamp(station, old_pan + dpan, old_tilt + dtilt)
        angles[station]["pan"] = round(pan, 2)
        angles[station]["tilt"] = round(tilt, 2)
        sent = (angles[station]["pan"], angles[station]["tilt"])
        rates = None
        if pan_motor.connected(station) or pan_motor.tilt_connected(station):
            rates = ((pan - old_pan) / STICK_DT, (tilt - old_tilt) / STICK_DT)
    if release:
        follow.reset(station)
        stop_rate(station)
    _move(station, *sent)
    if rates is not None:
        pan_motor.set_dps(rates[0], station)
        pan_motor.set_tilt(rates[1], station)


def _clip_rate(station, pan_dps, tilt_dps):
    ang = angles[station]
    lim = limits[station]
    if ang["pan"] <= lim["minPan"] + 0.05 and pan_dps < 0:
        pan_dps = 0.0
    if ang["pan"] >= lim["maxPan"] - 0.05 and pan_dps > 0:
        pan_dps = 0.0
    if ang["tilt"] <= lim["minTilt"] + 0.05 and tilt_dps < 0:
        tilt_dps = 0.0
    if ang["tilt"] >= lim["maxTilt"] - 0.05 and tilt_dps > 0:
        tilt_dps = 0.0
    return pan_dps, tilt_dps


def drive(station, pan_dps, tilt_dps):
    """Hold a pan/tilt speed while auto-trace is on. The speed runs until the next command."""
    now = time.monotonic()
    tel = _telemetry(station)
    motor_pan = pan_motor.connected(station)
    motor_tilt = pan_motor.tilt_connected(station)
    with _lock:
        if estop or not trace[station]:
            return
        if station == "gunner" and _commander_owns_gunner(now):
            return
        if tel is not None and not motor_pan and not motor_tilt:
            angles[station]["pan"] = round(tel[0], 2)
            angles[station]["tilt"] = round(tel[1], 2)
        else:
            dt = min(0.2, now - _integ_at[station]) if _integ_at[station] else 0.0
            _integ_at[station] = now
            held = _hold[station]
            pan, tilt = _clamp(
                station,
                angles[station]["pan"] + held[0] * dt,
                angles[station]["tilt"] + held[1] * dt,
            )
            if tel is not None:
                if not motor_pan:
                    pan = tel[0]
                if not motor_tilt:
                    tilt = tel[1]
                pan, tilt = _clamp(station, pan, tilt)
            angles[station]["pan"] = round(pan, 2)
            angles[station]["tilt"] = round(tilt, 2)
        pan_dps, tilt_dps = _clip_rate(station, round(float(pan_dps), 2), round(float(tilt_dps), 2))
        _hold[station] = (pan_dps, tilt_dps)
        prev = _sent[station]
        changed = prev is None or abs(prev[0] - pan_dps) > 0.05 or abs(prev[1] - tilt_dps) > 0.05
        if not changed and now - _sent_at[station] < 0.1:
            if motor_pan:
                pan_motor.set_dps(pan_dps, station)
            if motor_tilt:
                pan_motor.set_tilt(tilt_dps, station)
            return
        _sent[station] = (pan_dps, tilt_dps)
        _sent_at[station] = now
    _velocity(station, pan_dps, tilt_dps)


def _axes(station):
    from turret import protocol as p
    if station == "gunner":
        return p.Axis.MAIN_PAN, p.Axis.MAIN_TILT
    return p.Axis.SEARCH_PAN, p.Axis.SEARCH_TILT


def _on_pan_motor(station):
    return pan_motor.connected(station)


def _on_tilt_motor(station):
    return pan_motor.tilt_connected(station)


def _move(station, pan, tilt):
    link = _link
    if link is None:
        return
    pan_axis, tilt_axis = _axes(station)
    if not _on_pan_motor(station):
        link.set_position(pan_axis, pan, 60.0)
    if not _on_tilt_motor(station):
        link.set_position(tilt_axis, tilt, 60.0)


def _velocity(station, pan_dps, tilt_dps):
    if _on_pan_motor(station):
        pan_motor.set_dps(pan_dps, station)
    if _on_tilt_motor(station):
        pan_motor.set_tilt(tilt_dps, station)
    link = _link
    if link is None:
        return
    pan_axis, tilt_axis = _axes(station)
    if not _on_pan_motor(station):
        link.set_velocity(pan_axis, float(pan_dps))
    if not _on_tilt_motor(station):
        link.set_velocity(tilt_axis, float(tilt_dps))


def stop_rate(station):
    _hold[station] = (0.0, 0.0)
    _sent[station] = (0.0, 0.0)
    _velocity(station, 0.0, 0.0)


def open_motors(cfg):
    """Open every saved shaft. An empty port leaves that shaft closed."""
    opened = {}
    for station in ("gunner", "commander"):
        opened[station] = {}
        for axis in ("pan", "tilt"):
            src = _saved_motor(cfg, station, axis)
            src.setdefault("port", "")
            opened[station][axis] = pan_motor.open_axis(station, axis, src)
    return opened


def _saved_motor(cfg, station, axis):
    motors = cfg.get("motors") if isinstance(cfg, dict) else None
    if isinstance(motors, dict):
        block = motors.get(station)
        if isinstance(block, dict) and isinstance(block.get(axis), dict):
            return dict(block[axis])
    if station == "gunner" and isinstance(cfg, dict):
        old = cfg.get("pan_motor" if axis == "pan" else "tilt_motor")
        if isinstance(old, dict):
            return dict(old)
    return {}


def open_pan_motor(cfg=None):
    """Open the PORT4 R6L for gunner pan. No port leaves pan on the ESP."""
    return pan_motor.open(cfg or {})


def open_tilt_motor(cfg=None):
    """Open the PORT3 R6L for gunner tilt. No port leaves tilt on the ESP."""
    return pan_motor.open_tilt(cfg or {})


def _board_ports():
    """ESP serial ports. The FT4232H motor box shares ttyUSB and is not the ESP."""
    found = sorted(
        glob.glob("/dev/cu.usbmodem*")
        + glob.glob("/dev/ttyACM*")
        + glob.glob("/dev/ttyUSB*")
    )
    motor = set()
    by_id = Path("/dev/serial/by-id")
    if by_id.is_dir():
        for entry in by_id.iterdir():
            if "FT8LB8Z8" not in entry.name:
                continue
            try:
                motor.add(entry.resolve())
            except OSError:
                pass
    kept = []
    for port in found:
        try:
            if Path(port).resolve() in motor:
                continue
        except OSError:
            continue
        kept.append(port)
    return kept


def open_link():
    """Open the Espressif board on the current usbmodem port and enable the axes."""
    global _link
    ports = _board_ports()
    if not ports:
        return None
    sys.path.insert(0, str(_ROOT / "laptop"))
    from turret.link import TurretLink
    _link = TurretLink(ports[0]).open()
    _link.enable(True)
    return ports[0]


def zero(which):
    with _lock:
        if estop:
            return False
        names = ("gunner", "commander") if which == "ALL" else (which,)
        for name in names:
            angles[name] = {"pan": 0.0, "tilt": 0.0}
            trace[name] = False
        parked = list(names)
    for name in parked:
        follow.reset(name)
        stop_rate(name)
        _move(name, 0.0, 0.0)
    return True


def set_sensor(station, mode):
    with _lock:
        sensor[station] = mode


def set_lock(station, box_id):
    with _lock:
        locked[station] = box_id or None


def set_ai(station, on):
    stop = False
    with _lock:
        ai[station] = bool(on)
        if not on:
            locked[station] = None
            if trace[station]:
                trace[station] = False
                stop = True
    if stop:
        follow.reset(station)
        stop_rate(station)


def set_trace(station, on):
    with _lock:
        blocked = station == "gunner" and on and _commander_owns_gunner()
        trace[station] = bool(on) and ai[station] and not estop and not blocked
        enabled = trace[station]
    follow.reset(station)
    if not enabled:
        stop_rate(station)


def trace_on(station):
    with _lock:
        return trace[station]


def set_limits(station, lim):
    with _lock:
        for key in ("minPan", "maxPan", "minTilt", "maxTilt"):
            if key in lim:
                limits[station][key] = float(lim[key])


def set_estop(on):
    global estop, safety, fire
    with _lock:
        estop = bool(on)
        if estop:
            safety = False
            fire = False
            trace["gunner"] = False
            trace["commander"] = False
            _override_at["gunner"] = 0.0
    if estop:
        follow.reset("gunner")
        follow.reset("commander")
        pan_motor.stop()
    if _link is not None and estop:
        _link.stop_all()


def set_safety(on):
    global safety, fire
    with _lock:
        if estop:
            return
        safety = bool(on)
        if not safety:
            fire = False


def set_fire(on):
    global fire
    with _lock:
        if on and (not safety or estop or ammo <= 0):
            fire = False
            return
        fire = bool(on)


def reload():
    global ammo
    with _lock:
        ammo = 250


def tick(dt):
    global ammo, fire, _acc
    with _lock:
        if not fire:
            return
        _acc += dt
        while _acc >= 0.085 and ammo > 0:
            _acc -= 0.085
            ammo -= 1
        if ammo <= 0:
            ammo = 0
            fire = False


def ai_on(station):
    with _lock:
        return ai[station]


def lock_of(station):
    with _lock:
        return locked[station]


def view():
    with _lock:
        state = {
            "estop": estop, "safety": safety, "fire": fire, "ammo": ammo,
            "gunner": {
                "angle": dict(angles["gunner"]), "lock": locked["gunner"], "ai": ai["gunner"],
                "trace": trace["gunner"], "sensor": sensor["gunner"], "override": _commander_owns_gunner(),
            },
            "commander": {"angle": dict(angles["commander"]), "lock": locked["commander"], "ai": ai["commander"], "trace": trace["commander"], "sensor": sensor["commander"]},
            "limits": {"gunner": dict(limits["gunner"]), "commander": dict(limits["commander"])},
        }
    link = _link
    tel = None if link is None or link.latest is None else link.latest[1]
    state["esp"] = None if tel is None else [round(a, 2) for a in tel.angles]
    state["pan_motor"] = pan_motor.status()
    return state
