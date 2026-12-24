import socket
import ssl


def _length(size: int) -> bytes:
    if size < 128:
        return bytes([size])
    raw = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _length(len(value)) + value


def _integer(value: int) -> bytes:
    raw = value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _tlv(0x02, raw)


def bind_request(username: str, password: str, message_id: int = 1) -> bytes:
    body = _integer(3) + _tlv(0x04, username.encode()) + _tlv(0x80, password.encode())
    return _tlv(0x30, _integer(message_id) + _tlv(0x60, body))


def _read_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    tag = data[offset]
    offset += 1
    size = data[offset]
    offset += 1
    if size & 0x80:
        count = size & 0x7F
        size = int.from_bytes(data[offset : offset + count], "big")
        offset += count
    return tag, data[offset : offset + size], offset + size


def bind_succeeded(response: bytes) -> bool:
    try:
        _tag, message, _end = _read_tlv(response, 0)
        offset = 0
        _tag, _message_id, offset = _read_tlv(message, offset)
        tag, payload, _offset = _read_tlv(message, offset)
        if tag != 0x61:
            return False
        enum_tag, code, _end = _read_tlv(payload, 0)
        return enum_tag == 0x0A and code == b"\x00"
    except (IndexError, ValueError):
        return False


def directory_bind(host: str, port: int, use_tls: bool, verify: bool, username: str, password: str) -> bool:
    if not host or not username or not password:
        return False
    raw = socket.create_connection((host, port), timeout=5)
    try:
        sock = raw
        if use_tls:
            context = ssl.create_default_context()
            if not verify:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            sock = context.wrap_socket(raw, server_hostname=host)
        sock.sendall(bind_request(username, password))
        chunks = []
        while True:
            piece = sock.recv(4096)
            if not piece:
                break
            chunks.append(piece)
            data = b"".join(chunks)
            if len(data) >= 2 and bind_succeeded(data):
                return True
            if len(data) > 8 and b"\x61" in data:
                return bind_succeeded(data)
        return bind_succeeded(b"".join(chunks))
    except OSError:
        return False
    finally:
        raw.close()


def bind_name(username: str, domain: str) -> str:
    name = username.strip()
    if "@" in name or "\\" in name or not domain.strip():
        return name
    return f"{name}@{domain.strip()}"
