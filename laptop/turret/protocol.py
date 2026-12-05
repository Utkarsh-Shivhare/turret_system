"""Frame encoding/decoding for the laptop <-> ESP32 link. Spec: PROTOCOL.md."""
import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import List, Optional, Tuple

SOF = b"\xAA\x55"
MAX_PAYLOAD = 64
HEADER_LEN = 5          # SOF(2) + LEN + MSG_ID + SEQ
FRAME_OVERHEAD = HEADER_LEN + 2  # + CRC16
NUM_AXES = 4


class Axis(IntEnum):
    SEARCH_PAN = 0
    SEARCH_TILT = 1
    MAIN_PAN = 2
    MAIN_TILT = 3


class Msg(IntEnum):
    # laptop -> ESP
    HEARTBEAT = 0x01
    PING = 0x02
    SET_VEL = 0x10
    SET_POS = 0x11
    STOP_ALL = 0x12
    HOME = 0x13
    ENABLE = 0x14
    FIRE = 0x20
    FLYWHEEL = 0x21
    LASER = 0x22
    # ESP -> laptop
    TELEMETRY = 0x80
    PONG = 0x81
    LOG = 0x82


class Status(IntFlag):
    WATCHDOG_TRIPPED = 1 << 0
    MOTORS_ENABLED = 1 << 1
    TRIGGER_ACTIVE = 1 << 2
    FLYWHEEL_ON = 1 << 3
    LASER_ON = 1 << 4
    MAIN_TILT_UPPER_LIMIT = 1 << 5
    MAIN_TILT_LOWER_LIMIT = 1 << 6
    SIMULATED_AXES = 1 << 7
    CRC_ERRORS = 1 << 8


def crc16_ccitt(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def encode_frame(msg_id: int, seq: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload {len(payload)} bytes > {MAX_PAYLOAD}")
    body = bytes((len(payload), msg_id & 0xFF, seq & 0xFF)) + payload
    return SOF + body + struct.pack("<H", crc16_ccitt(body))


@dataclass
class Frame:
    msg_id: int
    seq: int
    payload: bytes


class FrameDecoder:
    """Turns an arbitrary byte stream into frames, resyncing on garbage or bad CRC."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.crc_errors = 0
        self.dropped_bytes = 0

    def feed(self, data: bytes) -> List[Frame]:
        self._buf.extend(data)
        frames: List[Frame] = []
        while True:
            start = self._buf.find(SOF)
            if start < 0:
                # Keep a trailing 0xAA in case it is the first half of the next SOF.
                keep = 1 if self._buf[-1:] == SOF[:1] else 0
                self.dropped_bytes += len(self._buf) - keep
                del self._buf[: len(self._buf) - keep]
                return frames
            if start:
                self.dropped_bytes += start
                del self._buf[:start]
            if len(self._buf) < HEADER_LEN:
                return frames
            length = self._buf[2]
            if length > MAX_PAYLOAD:
                self.dropped_bytes += 2
                del self._buf[:2]
                continue
            total = FRAME_OVERHEAD + length
            if len(self._buf) < total:
                return frames
            body = bytes(self._buf[2 : HEADER_LEN + length])
            (crc_rx,) = struct.unpack_from("<H", self._buf, HEADER_LEN + length)
            if crc_rx != crc16_ccitt(body):
                self.crc_errors += 1
                self.dropped_bytes += 2
                del self._buf[:2]
                continue
            frames.append(Frame(msg_id=body[1], seq=body[2], payload=body[3:]))
            del self._buf[:total]


# ---------- laptop -> ESP payloads ----------

def payload_set_vel(axis: int, deg_per_s: float) -> bytes:
    return struct.pack("<Bf", axis, deg_per_s)


def payload_set_pos(axis: int, deg: float, vmax_dps: float) -> bytes:
    return struct.pack("<Bff", axis, deg, vmax_dps)


def payload_axis(axis: int) -> bytes:
    return struct.pack("<B", axis)


def payload_bool(on: bool) -> bytes:
    return struct.pack("<B", 1 if on else 0)


def payload_fire(ms: int) -> bytes:
    return struct.pack("<H", max(0, min(int(ms), 0xFFFF)))


def payload_ping(token: int) -> bytes:
    return struct.pack("<I", token & 0xFFFFFFFF)


# ---------- ESP -> laptop payloads ----------

_TELEMETRY = struct.Struct("<Q4f4fHB")
_PONG = struct.Struct("<IQ")


@dataclass
class Telemetry:
    t_us: int
    angles: Tuple[float, float, float, float]
    rates: Tuple[float, float, float, float]
    status: Status
    last_rx_seq: int


@dataclass
class Pong:
    token: int
    t_us: int


def pack_telemetry(t: Telemetry) -> bytes:
    return _TELEMETRY.pack(t.t_us, *t.angles, *t.rates, int(t.status), t.last_rx_seq)


def unpack_telemetry(payload: bytes) -> Telemetry:
    v = _TELEMETRY.unpack(payload)
    return Telemetry(t_us=v[0], angles=tuple(v[1:5]), rates=tuple(v[5:9]),
                     status=Status(v[9]), last_rx_seq=v[10])


def pack_pong(p: Pong) -> bytes:
    return _PONG.pack(p.token, p.t_us)


def unpack_pong(payload: bytes) -> Pong:
    token, t_us = _PONG.unpack(payload)
    return Pong(token=token, t_us=t_us)


def decode_message(frame: Frame) -> Optional[object]:
    """Returns a Telemetry, Pong or str (LOG); None for unknown IDs or bad sizes."""
    try:
        if frame.msg_id == Msg.TELEMETRY:
            return unpack_telemetry(frame.payload)
        if frame.msg_id == Msg.PONG:
            return unpack_pong(frame.payload)
        if frame.msg_id == Msg.LOG:
            return frame.payload.decode("utf-8", errors="replace")
    except struct.error:
        return None
    return None
