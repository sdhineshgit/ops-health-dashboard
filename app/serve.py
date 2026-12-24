import asyncio
import socket
import sys
import threading
import time

import uvicorn

from app.log_store import log_path, setup_logging, trim_log
from app.tls_store import tls_files

PUBLIC_PORT = 8080
INTERNAL_HTTPS_PORT = 18080
TLS_HANDSHAKE = 0x16


class Tee:
    def __init__(self, stream, path):
        self.stream = stream
        self.path = path
        trim_log(path)
        self.file = path.open("a", encoding="utf-8", errors="replace")

    def write(self, data):
        self.stream.write(data)
        self.file.write(data)
        self.file.flush()
        return len(data)

    def flush(self):
        self.stream.flush()
        self.file.flush()

    def isatty(self):
        return False


def redirect_target(request: bytes, fallback_host: str) -> str:
    head = request.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace")
    lines = head.split("\r\n")
    path = "/"
    if lines and " " in lines[0]:
        parts = lines[0].split(" ")
        if len(parts) >= 2 and parts[1].startswith("/"):
            path = parts[1]
    host = fallback_host
    for line in lines[1:]:
        if line.lower().startswith("host:"):
            host = line.split(":", 1)[1].strip() or fallback_host
            break
    if host.endswith(":80"):
        host = host[:-3]
    if ":" not in host:
        host = f"{host}:{PUBLIC_PORT}"
    return f"https://{host}{path}"


def redirect_response(request: bytes, fallback_host: str) -> bytes:
    location = redirect_target(request, fallback_host)
    body = f"Redirecting to {location}\n".encode()
    headers = (
        "HTTP/1.1 301 Moved Permanently\r\n"
        f"Location: {location}\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n"
        "\r\n"
    )
    return headers.encode("ascii") + body


def _run(host: str, port: int, tls: tuple[str, str] | None = None) -> None:
    options = {"app": "app.main:app", "host": host, "port": port}
    if tls:
        options["ssl_certfile"] = tls[0]
        options["ssl_keyfile"] = tls[1]
    uvicorn.run(**options)


def _wait_for_port(host: str, port: int) -> None:
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"HTTPS did not start on {host}:{port}.")


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError, OSError):
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except (ConnectionError, OSError):
            pass


async def _read_http_head(reader: asyncio.StreamReader, initial: bytes) -> bytes:
    data = initial
    while b"\r\n\r\n" not in data and len(data) < 65536:
        chunk = await asyncio.wait_for(reader.read(1024), timeout=5)
        if not chunk:
            break
        data += chunk
    return data


async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        first = await asyncio.wait_for(reader.read(1), timeout=10)
        if not first:
            return
        if first[0] == TLS_HANDSHAKE:
            backend_reader, backend_writer = await asyncio.open_connection("127.0.0.1", INTERNAL_HTTPS_PORT)
            backend_writer.write(first)
            await backend_writer.drain()
            await asyncio.gather(_pipe(reader, backend_writer), _pipe(backend_reader, writer))
            return
        request = await _read_http_head(reader, first)
        peer = writer.get_extra_info("sockname")
        fallback = f"127.0.0.1:{PUBLIC_PORT}"
        if peer and peer[0] not in {"0.0.0.0", "::"}:
            fallback = f"{peer[0]}:{PUBLIC_PORT}"
        writer.write(redirect_response(request, fallback))
        await writer.drain()
    except (asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except (ConnectionError, OSError):
            pass


async def _serve_shared_port() -> None:
    server = await asyncio.start_server(_handle_client, "0.0.0.0", PUBLIC_PORT)
    async with server:
        await server.serve_forever()


def main() -> None:
    setup_logging()
    container_log = log_path("container")
    sys.stdout = Tee(sys.stdout, container_log)
    sys.stderr = Tee(sys.stderr, container_log)
    files = tls_files()
    if not files:
        _run("0.0.0.0", PUBLIC_PORT)
        return
    thread = threading.Thread(
        target=_run,
        args=("127.0.0.1", INTERNAL_HTTPS_PORT, files),
        daemon=True,
    )
    thread.start()
    _wait_for_port("127.0.0.1", INTERNAL_HTTPS_PORT)
    asyncio.run(_serve_shared_port())


if __name__ == "__main__":
    main()
