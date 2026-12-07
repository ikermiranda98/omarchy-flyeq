#!/usr/bin/env python3
"""Minimal SDP client: find the RFCOMM channel of a service.

No dependencies beyond Python's Bluetooth sockets. Used by flyeqd instead of
guessing RFCOMM channels 1..30.

The Airoha SDP server is picky: it answers 16-bit base UUID search patterns
but rejects 128-bit ones with InvalidRequestSyntax. So a custom UUID is found
by browsing the public root and filtering the returned records.
"""

from __future__ import annotations

import socket
import struct

SDP_PSM = 0x0001
PUBLIC_BROWSE_ROOT = "00001002-0000-1000-8000-00805f9b34fb"
BASE_UUID_SUFFIX = "00001000800000805f9b34fb"

# Attribute IDs we ask for: ServiceClassIDList, ProtocolDescriptorList,
# BluetoothProfileDescriptorList, ServiceName.
WANTED_ATTRIBUTES = (0x0001, 0x0004, 0x0009, 0x0100)


def u16(value: int) -> bytes:
    return bytes([0x09]) + struct.pack(">H", value)


def seq(payload: bytes) -> bytes:
    """Length-prefixed data element sequence (type 6)."""
    n = len(payload)
    if n < 0x100:
        return bytes([0x35, n]) + payload
    if n < 0x10000:
        return bytes([0x36]) + struct.pack(">H", n) + payload
    return bytes([0x37]) + struct.pack(">I", n) + payload


def uuid_de(text: str) -> bytes:
    """Encode a UUID, using the 16-bit form for base UUIDs (0x0000xxxx-...)."""
    clean = text.replace("-", "").lower()
    if len(clean) == 32 and clean.startswith("0000") and clean[8:] == BASE_UUID_SUFFIX:
        return bytes([0x19]) + struct.pack(">H", int(clean[4:8], 16))
    return bytes([0x1C]) + bytes.fromhex(clean)


def parse_de(data: bytes, offset: int = 0) -> tuple[int, object, int]:
    """Return (type descriptor, value, next offset)."""
    head = data[offset]
    offset += 1
    kind = head >> 3
    size = head & 0x07
    if size == 5:
        length = data[offset]
        offset += 1
    elif size == 6:
        length = struct.unpack_from(">H", data, offset)[0]
        offset += 2
    elif size == 7:
        length = struct.unpack_from(">I", data, offset)[0]
        offset += 4
    else:
        # SDP encodes fixed sizes as powers of two: 0 -> 1 byte, 1 -> 2, ...
        length = 1 << size
    body = data[offset:offset + length]
    offset += length
    if kind == 0:      # nil
        return kind, None, offset
    if kind == 1:      # unsigned integer
        return kind, int.from_bytes(body, "big"), offset
    if kind == 3:      # UUID (hex string, short form stays short)
        return kind, body.hex(), offset
    if kind == 5:      # text
        return kind, body.decode("utf-8", "replace"), offset
    if kind == 6:      # sequence
        items, at = [], 0
        while at < len(body):
            k, v, at = parse_de(body, at)
            items.append((k, v))
        return kind, items, offset
    if kind == 8:      # boolean
        return kind, bool(body[0]) if body else False, offset
    return kind, body, offset


def _search(address: str, pattern_uuid: str, timeout: float) -> list[dict] | None:
    """Run one ServiceSearchAttributeRequest. None means the request failed."""
    sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
    sock.settimeout(timeout)
    try:
        sock.connect((address, SDP_PSM))
    except OSError:
        sock.close()
        return None

    pattern = seq(uuid_de(pattern_uuid))
    attributes = seq(b"".join(u16(attr) for attr in WANTED_ATTRIBUTES))
    params = pattern + struct.pack(">H", 0xFFFF) + attributes + b"\x00"
    request = bytes([0x06]) + struct.pack(">HH", 0x1234, len(params)) + params
    try:
        sock.sendall(request)
        response = b""
        while len(response) < 5 or len(response) < 5 + struct.unpack_from(">H", response, 3)[0]:
            chunk = sock.recv(4096)
            if not chunk:
                break
            response += chunk
    except OSError:
        sock.close()
        return None
    sock.close()

    # 0x07 = ServiceSearchAttributeResponse; 0x01 = ErrorResponse.
    if len(response) < 7 or response[0] != 0x07:
        return None
    total = struct.unpack_from(">H", response, 3)[0]
    body = response[5:5 + total]
    if len(body) < 2:
        return []
    byte_count = struct.unpack_from(">H", body, 0)[0]
    attr_list = body[2:2 + byte_count]
    records: list[dict] = []
    try:
        kind, entries, _ = parse_de(attr_list)
        if kind != 6:
            return []
        for _, record in entries:
            if not isinstance(record, list):
                continue
            pairs: dict[int, object] = {}
            i = 0
            while i + 1 < len(record):
                attr_id = record[i][1]
                pairs[int(attr_id)] = record[i + 1][1]
                i += 2
            records.append(pairs)
    except (IndexError, ValueError, TypeError):
        return []
    return records


def _classes(record: dict) -> list[str]:
    value = record.get(0x0001)
    if not isinstance(value, list):
        return []
    return [item[1] for item in value if isinstance(item[1], str)]


def _name(record: dict) -> str:
    value = record.get(0x0100)
    return value if isinstance(value, str) else ""


def _rfcomm_channels(record: dict) -> list[int]:
    """RFCOMM channels from the ProtocolDescriptorList of one record."""
    value = record.get(0x0004)
    if not isinstance(value, list):
        return []
    channels: list[int] = []
    for _, protocol in value:
        if not isinstance(protocol, list):
            continue
        items = [item[1] for item in protocol]
        if len(items) >= 2 and isinstance(items[0], str) \
                and items[0].startswith("0003"):
            channels.append(int(items[1]) & 0xFF)
    return channels


def list_services(address: str, timeout: float = 6.0) -> list[dict]:
    """Browse the public root; fall back to an SPP search."""
    records = _search(address, PUBLIC_BROWSE_ROOT, timeout)
    if not records:
        records = _search(address, "00001101-0000-1000-8000-00805f9b34fb", timeout)
    return records or []


def find_rfcomm_channels(address: str, service_uuid: str, timeout: float = 6.0) -> list[int]:
    """RFCOMM channels advertised for service_uuid, lowest first."""
    clean = service_uuid.replace("-", "").lower()
    # A direct 16-bit search works on these buds; 128-bit patterns do not.
    records = _search(address, service_uuid, timeout)
    if not records:
        records = list_services(address, timeout)
    channels: set[int] = set()
    for record in records:
        classes = _classes(record)
        matches = clean in classes or any(c.endswith(clean[-8:]) for c in classes)
        if matches or not classes:
            channels.update(_rfcomm_channels(record))
    return sorted(channels)


def find_race_channels(address: str, timeout: float = 6.0) -> list[int]:
    """Channels of the Airoha_APP service, falling back to every RFCOMM one."""
    custom = "00000000000000000099aabbccddeeff"
    records = list_services(address, timeout)
    preferred: set[int] = set()
    fallback: set[int] = set()
    for record in records:
        channels = _rfcomm_channels(record)
        if not channels:
            continue
        fallback.update(channels)
        classes = [c.lower() for c in _classes(record)]
        if custom in classes or "airoha" in _name(record).lower():
            preferred.update(channels)
    return sorted(preferred or fallback)


if __name__ == "__main__":
    import sys
    target = sys.argv[1]
    if len(sys.argv) > 2:
        print(find_rfcomm_channels(target, sys.argv[2]))
    else:
        for service in list_services(target):
            print(_classes(service), _name(service), _rfcomm_channels(service))
        print("race:", find_race_channels(target))
