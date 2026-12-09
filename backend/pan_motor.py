"""Gunner pan and tilt on the R6L drives.

Both shafts use communication speed (P03.00 = 3) and command 7. The sign of
P03.56 is the direction. DI1 is the servo enable: it stays off while the
stick is idle and comes on only for the duration of a jog.

Pan is PORT4 and tilt is PORT3 on the same USB-RS485 box. On the Mac those
adapters are /dev/cu.usbserial-FT8LB8Z83 and /dev/cu.usbserial-FT8LB8Z82. On
the Jetson the same serial numbers appear under /dev/serial/by-id. A command
is a rate in deg/s. The worker jogs while fresh commands keep arriving and
stops when they stop. No matching port leaves that axis on the ESP.
"""
import atexit
import glob
import threading
import time
from pathlib import Path

RELEASE_S = 0.4
DEADBAND_DPS = 0.4
_DEFAULTS = {
    "port": "/dev/cu.usbserial-FT8LB8Z83",
    "baud": 115200,
    "slave": 1,
    "min_rpm": 30,
    "max_rpm": 300,
    "max_dps": 26.0,
    "accel_ms": 80,
    "decel_ms": 80,
    "sign": 1,
}

P02_00 = 200
P02_01 = 201
P03_00 = 300
P03_54 = 354
P03_55 = 355
P03_56 = 356
P03_59 = 359
P04_12 = 412
P04_13 = 413
P04_14 = 414
P13_01 = 1301
P13_36 = 1336
P13_53 = 1353

_STATIONS = ("gunner", "commander")
_AXES = ("pan", "tilt")
_motors = {f"{station}_{axis}": None for station in _STATIONS for axis in _AXES}
_errors = {name: "" for name in _motors}
_shutdown_registered = False


def _key(station, axis):
    return f"{station}_{axis}"


def signed_rpm(dps, max_rpm, max_dps):
    """Deg/s to a signed rpm. The sign is the shaft direction. 0 stops."""
    if max_dps <= 0 or abs(dps) < DEADBAND_DPS:
        return 0
    rpm = int(round(min(max_rpm, abs(dps) / max_dps * max_rpm)))
    if rpm < 1:
        return 0
    return rpm if dps > 0 else -rpm


def _crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc & 0xFFFF


def _frame(pdu):
    crc = _crc16(pdu)
    return pdu + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def _crc_ok(frame):
    return len(frame) >= 4 and _crc16(frame[:-2]) == (frame[-2] | (frame[-1] << 8))


def _pick_port(preferred):
    """Resolve a port path or glob. One match wins; several matches stay closed."""
    if preferred:
        found = sorted(glob.glob(preferred))
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            return None
    for pattern in ("/dev/cu.usbserial*", "/dev/ttyUSB*"):
        found = sorted(glob.glob(pattern))
        if len(found) == 1:
            return found[0]
    return None


def _resolve_port(preferred):
    """Use the chosen path only. A missing choice stays closed instead of grabbing another port."""
    if not preferred:
        return None
    found = sorted(glob.glob(str(preferred)))
    if len(found) == 1:
        return found[0]
    return None


def _port_label(path):
    name = Path(path).name
    if "-if" in name:
        head, _, tail = name.rpartition("-if")
        serial = head.split("_")[-1] or head
        return f"{serial} if{tail.split('-')[0]}"
    return name


def list_ports(remember=()):
    """Serial ports plugged in now, plus any saved path that is currently missing."""
    rows = []
    seen_real = set()
    seen_path = set()

    def add(path, present):
        text = str(path)
        if not text or text in seen_path:
            return
        real = text
        if present:
            try:
                real = str(Path(text).resolve())
            except OSError:
                return
            if real in seen_real:
                return
            seen_real.add(real)
        seen_path.add(text)
        rows.append({"path": text, "name": _port_label(text), "present": bool(present)})

    by_id = Path("/dev/serial/by-id")
    if by_id.is_dir():
        for entry in sorted(by_id.iterdir()):
            add(entry, True)
    for pattern in ("/dev/cu.usbserial*", "/dev/ttyUSB*", "/dev/ttyACM*", "/dev/cu.usbmodem*"):
        for path in sorted(glob.glob(pattern)):
            add(path, True)
    for path in remember:
        text = str(path or "")
        if not text or text in seen_path:
            continue
        found = sorted(glob.glob(text))
        if len(found) == 1:
            add(found[0], True)
        else:
            add(text, False)
    return rows


class _Drive:
    def __init__(self, cfg, label):
        self.label = label
        if isinstance(cfg, dict) and "port" in cfg:
            self.port = _resolve_port(cfg.get("port"))
        else:
            self.port = _pick_port("")
        self.baud = int(cfg.get("baud", _DEFAULTS["baud"]))
        self.slave = int(cfg.get("slave", _DEFAULTS["slave"]))
        self.min_rpm = int(cfg.get("min_rpm", _DEFAULTS["min_rpm"]))
        self.max_rpm = int(cfg.get("max_rpm", _DEFAULTS["max_rpm"]))
        self.max_dps = float(cfg.get("max_dps", _DEFAULTS["max_dps"]))
        self.accel_ms = int(cfg.get("accel_ms", _DEFAULTS["accel_ms"]))
        self.decel_ms = int(cfg.get("decel_ms", _DEFAULTS["decel_ms"]))
        self.sign = 1 if float(cfg.get("sign", _DEFAULTS["sign"])) >= 0 else -1
        self._ser = None
        self._saved = {}
        self._started = False
        self._run = False
        self._thread = None
        self._lock = threading.Lock()
        self._io = threading.Lock()
        self._dps = 0.0
        self._at = 0.0
        self._direction = 0
        self._rpm = 0
        self._fault = 0
        self._di_func = 0
        self._enabled = False

    def open(self):
        if not self.port:
            return None
        import serial

        self._ser = serial.Serial(
            self.port, self.baud, bytesize=8, parity="N", stopbits=1, timeout=0.25
        )
        try:
            self._arm()
        except Exception:
            self._restore()
            self._ser.close()
            self._ser = None
            self._started = False
            raise
        self._run = True
        self._thread = threading.Thread(target=self._loop, name="pan-motor", daemon=True)
        self._thread.start()
        return self.port

    def close(self):
        self._run = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._ser is None:
            return
        with self._io:
            try:
                self._restore()
            except Exception as exc:
                print(f"{self.label}: {exc}", flush=True)
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        self._direction = 0
        self._rpm = 0

    def set_dps(self, dps):
        if not self._run:
            return
        with self._lock:
            self._dps = float(dps) * self.sign
            self._at = time.monotonic()

    def status(self):
        with self._lock:
            return {
                "connected": self._run,
                "port": self.port,
                "direction": self._direction,
                "rpm": self._rpm,
                "fault": self._fault,
            }

    def _arm(self):
        rpm = _signed16(self._read(P13_01, 1)[0])
        fault = self._read(P13_36, 1)[0]
        internal = self._read(P13_53, 1)[0]
        if fault not in (0, 490) or internal or abs(rpm) > 20:
            raise RuntimeError(f"not starting. speed {rpm} rpm fault {fault} internal {internal}")
        source = self._read(P03_00, 1)[0]
        di_func = self._read(P02_00, 1)[0]
        di_logic = self._read(P02_01, 1)[0]
        comm_speed = _signed16(self._read(P03_56, 1)[0])
        accel, decel = self._read(P03_54, 2)
        cap, fwd, rev = self._read(P04_12, 3)
        self._saved = {
            P03_00: source,
            P02_01: di_logic,
            P03_54: accel,
            P03_55: decel,
            P03_56: comm_speed & 0xFFFF,
            P03_59: 0,
            P04_12: cap,
            P04_13: fwd,
            P04_14: rev,
        }
        self._di_func = di_func
        self._started = True
        self._write(P04_12, self.max_rpm)
        self._write(P04_13, self.max_rpm)
        self._write(P04_14, self.max_rpm)
        self._write(P03_54, self.accel_ms)
        self._write(P03_55, self.decel_ms)
        self._write(P03_59, 0)
        self._write(P03_00, 3)
        if di_func == 1:
            # Logic 0 is normally open, so an unwired DI1 is servo off.
            self._write(P02_01, 0)
            self._enabled = False
            print(f"{self.label}: servo off until the stick moves", flush=True)
        else:
            print(f"{self.label}: DI1 left as function {di_func}, logic {di_logic}", flush=True)
        self._fault = fault

    def tune(self, accel_ms=None, decel_ms=None, max_rpm=None, max_dps=None, sign=None):
        """Apply stick-tuning changes. Accel and the speed cap are written if the port is open."""
        limits = False
        with self._lock:
            if accel_ms is not None:
                self.accel_ms = int(accel_ms)
                limits = True
            if decel_ms is not None:
                self.decel_ms = int(decel_ms)
                limits = True
            if max_rpm is not None:
                self.max_rpm = int(max_rpm)
                limits = True
            if max_dps is not None:
                self.max_dps = float(max_dps)
            if sign is not None:
                self.sign = 1 if float(sign) >= 0 else -1
            accel, decel, cap = self.accel_ms, self.decel_ms, self.max_rpm
        if not limits or not self._run or self._ser is None:
            return
        with self._io:
            if not self._run or self._ser is None:
                return
            self._write(P03_54, accel)
            self._write(P03_55, decel)
            self._write(P04_12, cap)
            self._write(P04_13, cap)
            self._write(P04_14, cap)

    def _loop(self):
        # shown is the signed rpm last sent. Command 7 follows that sign.
        shown = 0
        jogging = False
        polled_at = 0.0
        while self._run:
            with self._lock:
                dps = self._dps
                at = self._at
                max_rpm, max_dps = self.max_rpm, self.max_dps
            now = time.monotonic()
            if dps and now - at > RELEASE_S:
                with self._lock:
                    if self._at == at:
                        self._dps = 0.0
                        dps = 0.0
                    else:
                        dps = self._dps
            want = signed_rpm(dps, max_rpm, max_dps)
            fresh = False
            try:
                if want != shown:
                    with self._io:
                        if not self._run or self._ser is None:
                            return
                        same_way = shown != 0 and want != 0 and (shown > 0) == (want > 0)
                        if want == 0:
                            self._halt()
                            self._servo(False)
                            jogging = False
                        else:
                            self._servo(True)
                            self._write(P03_56, want)
                            if not jogging or not same_way:
                                if jogging and not same_way:
                                    self._write(P03_59, 0)
                                self._write(P03_59, 7)
                            jogging = True
                    shown = want
                    with self._lock:
                        self._direction = 0 if want == 0 else (1 if want > 0 else -1)
                        self._rpm = abs(want)
                        fresh = abs(self._dps - dps) > 1e-6
                elif jogging and now - polled_at > 1.0:
                    polled_at = now
                    self._poll()
            except Exception as exc:
                if _port_gone(exc):
                    print(f"{self.label}: usb unplugged, drive released", flush=True)
                    self._run = False
                    self._started = False
                    break
                print(f"{self.label}: {exc}", flush=True)
            if fresh:
                continue
            time.sleep(0.02)

    def _poll(self):
        with self._io:
            if not self._run or self._ser is None:
                return
            fault = self._read(P13_36, 1)[0]
        with self._lock:
            self._fault = fault
        if fault not in (0, 490):
            print(f"{self.label}: fault {fault}, stopping", flush=True)
            with self._lock:
                self._dps = 0.0
                self._at = time.monotonic()

    def _restore(self):
        if not self._started or self._ser is None:
            return
        try:
            self._halt()
        except Exception as exc:
            print(f"{self.label}: could not send stop: {exc}", flush=True)
        for address, value in self._saved.items():
            if address == P02_01 and self._di_func == 1:
                value = 0
            try:
                self._write(address, value)
            except Exception as exc:
                print(f"{self.label}: could not restore {address}: {exc}", flush=True)
        self._enabled = False
        print(f"{self.label}: drive restored", flush=True)

    def _servo(self, on):
        """DI1 enable. Off releases the shaft. On only while a jog is running."""
        if self._di_func != 1 or self._enabled == on:
            return
        self._write(P02_01, 1 if on else 0)
        self._enabled = on

    def _halt(self):
        self._write(P03_56, 0)
        self._write(P03_59, 5)
        self._write(P03_59, 0)

    def _transact(self, request, timeout=0.08):
        ser = self._ser
        ser.reset_input_buffer()
        ser.write(request)
        ser.flush()
        deadline = time.time() + timeout
        buf = b""
        ser.timeout = 0.03
        while time.time() < deadline:
            chunk = ser.read(128)
            if chunk:
                buf += chunk
                continue
            if buf:
                break
        return buf

    def _parse(self, response, function):
        if len(response) < 5 or response[0] != self.slave or not _crc_ok(response):
            return None
        if response[1] == (function | 0x80):
            raise RuntimeError(f"drive exception {response[2]} for function {function}")
        if response[1] != function:
            return None
        if function == 3:
            nbytes = response[2]
            payload = response[3:3 + nbytes]
            if len(payload) != nbytes:
                return None
            return [int.from_bytes(payload[i:i + 2], "big") for i in range(0, nbytes, 2)]
        if function in (6, 16):
            return [int.from_bytes(response[4:6], "big")]
        return None

    def _read(self, address, count):
        last = RuntimeError(f"bad read at {address}")
        for attempt in range(2):
            request = _frame(bytes((
                self.slave, 3,
                (address >> 8) & 0xFF, address & 0xFF,
                (count >> 8) & 0xFF, count & 0xFF,
            )))
            regs = self._parse(self._transact(request), 3)
            if regs is not None and len(regs) == count:
                return regs
            last = RuntimeError(f"bad read at {address}")
            if attempt == 0:
                time.sleep(0.05)
        raise last

    def _write(self, address, value):
        value &= 0xFFFF
        request = _frame(bytes((
            self.slave, 6,
            (address >> 8) & 0xFF, address & 0xFF,
            (value >> 8) & 0xFF, value & 0xFF,
        )))
        if self._parse(self._transact(request), 6) is None:
            raise RuntimeError(f"bad write at {address}")


def _signed16(value):
    return value - 0x10000 if value & 0x8000 else value


def _port_gone(exc):
    """True when the USB cable was pulled and the serial port no longer exists."""
    err = getattr(exc, "errno", None)
    text = str(exc).lower()
    return (
        err in (5, 6, 19)
        or "device not configured" in text
        or "no such device" in text
        or "input/output error" in text
    )


def _shutdown():
    close()


def _open_named(name, cfg, label):
    """Open one R6L. Returns the port, or None when that axis stays closed."""
    global _shutdown_registered
    current = _motors.get(name)
    if current is not None:
        return current.port if current._run else None
    chosen = str((cfg or {}).get("port") or "").strip()
    if not chosen:
        _errors[name] = ""
        return None
    drive = _Drive(cfg or {}, label)
    if not drive.port:
        _errors[name] = "that port is not on this machine"
        return None
    try:
        port = drive.open()
    except Exception as exc:
        _errors[name] = str(exc)
        print(f"{label}: {exc}", flush=True)
        return None
    if port is None:
        _errors[name] = "that port is not on this machine"
        return None
    _errors[name] = ""
    _motors[name] = drive
    if not _shutdown_registered:
        atexit.register(_shutdown)
        _shutdown_registered = True
    return port


def open_axis(station, axis, cfg=None):
    """Open one station shaft. An empty port leaves that shaft closed."""
    if station not in _STATIONS or axis not in _AXES:
        return None
    return _open_named(_key(station, axis), cfg or {}, f"{station} {axis}")


def open(cfg=None):
    """Open the gunner pan shaft."""
    return open_axis("gunner", "pan", cfg)


def open_tilt(cfg=None):
    """Open the gunner tilt shaft."""
    return open_axis("gunner", "tilt", cfg)


def reconnect(name, cfg=None):
    """Close one shaft and open the port in cfg. The other shafts stay as they are."""
    if name in ("pan", "tilt"):
        name = _key("gunner", name)
    if name not in _motors:
        return None
    drive = _motors.get(name)
    _motors[name] = None
    if drive is not None:
        drive.close()
    return _open_named(name, cfg or {}, name.replace("_", " "))


def last_error(name):
    return _errors.get(name, "")


def close():
    for name in list(_motors):
        drive = _motors[name]
        _motors[name] = None
        if drive is not None:
            drive.close()


def _live(name):
    drive = _motors.get(name)
    return drive is not None and drive._run


def connected(station="gunner"):
    return _live(_key(station, "pan"))


def tilt_connected(station="gunner"):
    return _live(_key(station, "tilt"))


def set_dps(dps, station="gunner"):
    drive = _motors.get(_key(station, "pan"))
    if drive is not None:
        drive.set_dps(dps)


def set_tilt(dps, station="gunner"):
    drive = _motors.get(_key(station, "tilt"))
    if drive is not None:
        drive.set_dps(dps)


def tune(name, **fields):
    drive = _motors.get(name)
    if drive is not None:
        drive.tune(**fields)


def stop():
    for station in _STATIONS:
        set_dps(0.0, station)
        set_tilt(0.0, station)


def _one_status(name):
    drive = _motors.get(name)
    if drive is None:
        return {"connected": False, "port": None, "direction": 0, "rpm": 0, "fault": None}
    return drive.status()


def status():
    return {
        station: {axis: _one_status(_key(station, axis)) for axis in _AXES}
        for station in _STATIONS
    }
