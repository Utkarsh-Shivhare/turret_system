import random

from turret import protocol as p

# Same vectors are checked in firmware/test_host/test_protocol.cpp, so both sides agree byte-for-byte.
SET_POS_VECTOR = "aa5509110702000036420000f0420c47"   # SET_POS seq=7 axis=2 45.5 deg vmax 120
HEARTBEAT_VECTOR = "aa55000100adff"                    # HEARTBEAT seq=0


def test_crc_check_value():
    assert p.crc16_ccitt(b"123456789") == 0x29B1


def test_encode_matches_shared_vectors():
    assert p.encode_frame(p.Msg.SET_POS, 7, p.payload_set_pos(2, 45.5, 120.0)).hex() == SET_POS_VECTOR
    assert p.encode_frame(p.Msg.HEARTBEAT, 0).hex() == HEARTBEAT_VECTOR


def test_roundtrip_single_frame():
    frames = p.FrameDecoder().feed(bytes.fromhex(SET_POS_VECTOR))
    assert len(frames) == 1
    f = frames[0]
    assert (f.msg_id, f.seq) == (p.Msg.SET_POS, 7)
    assert f.payload == p.payload_set_pos(2, 45.5, 120.0)


def test_byte_by_byte_and_garbage_resync():
    stream = b"\x00\xAA\x13garbage" + bytes.fromhex(SET_POS_VECTOR) + b"\xAA" + bytes.fromhex(HEARTBEAT_VECTOR)
    dec = p.FrameDecoder()
    frames = []
    for b in stream:
        frames += dec.feed(bytes([b]))
    assert [f.msg_id for f in frames] == [p.Msg.SET_POS, p.Msg.HEARTBEAT]
    assert dec.crc_errors == 0


def test_corrupted_frame_dropped_next_frame_kept():
    bad = bytearray(bytes.fromhex(SET_POS_VECTOR))
    bad[8] ^= 0xFF
    dec = p.FrameDecoder()
    frames = dec.feed(bytes(bad) + bytes.fromhex(HEARTBEAT_VECTOR))
    assert [f.msg_id for f in frames] == [p.Msg.HEARTBEAT]
    assert dec.crc_errors == 1


def test_oversize_length_rejected():
    frames = p.FrameDecoder().feed(b"\xAA\x55\xFF\x01\x00" + bytes.fromhex(HEARTBEAT_VECTOR))
    assert [f.msg_id for f in frames] == [p.Msg.HEARTBEAT]


def test_random_split_stream():
    rng = random.Random(1)
    sent = [p.encode_frame(p.Msg.SET_VEL, i, p.payload_set_vel(i % 4, i * 1.5)) for i in range(200)]
    stream = b"".join(sent)
    dec, got, i = p.FrameDecoder(), [], 0
    while i < len(stream):
        n = rng.randint(1, 40)
        got += dec.feed(stream[i:i + n])
        i += n
    assert [f.seq for f in got] == [i & 0xFF for i in range(200)]


def test_telemetry_roundtrip():
    t = p.Telemetry(t_us=123456789012, angles=(1.0, -2.5, 270.0, 75.0), rates=(10.0, 0.0, -360.0, 1.5),
                    status=p.Status.MOTORS_ENABLED | p.Status.SIMULATED_AXES, last_rx_seq=42)
    payload = p.pack_telemetry(t)
    assert len(payload) == 43
    frame = p.FrameDecoder().feed(p.encode_frame(p.Msg.TELEMETRY, 3, payload))[0]
    assert p.decode_message(frame) == t


def test_short_payload_returns_none():
    frame = p.Frame(msg_id=p.Msg.TELEMETRY, seq=0, payload=b"\x00" * 10)
    assert p.decode_message(frame) is None
