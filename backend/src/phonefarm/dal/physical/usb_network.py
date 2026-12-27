"""Host-side zero-sudo USB Internet Relay (TCP + DNS over `adb reverse`) for physical smartphones.

Allows physical smartphones (`Google Pixel 10a` etc.) with Wi-Fi strictly OFF (`0` BSSID leaks)
to reach external web & app services through `adb reverse tcp:<port> tcp:<port>`.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
from pathlib import Path

FRAME_TCP_CONNECT = 0x01
FRAME_DNS_QUERY = 0x02


def discover_host_nameservers(resolv_conf: Path = Path("/etc/resolv.conf")) -> list[str]:
    """Read system IPv4 DNS resolvers with public fallback."""
    servers: list[str] = []
    try:
        if resolv_conf.is_file():
            for line in resolv_conf.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if stripped.startswith("nameserver "):
                    parts = stripped.split()
                    if len(parts) >= 2 and ":" not in parts[1]:
                        servers.append(parts[1])
    except OSError:
        pass
    for fallback in ("1.1.1.1", "8.8.8.8"):
        if fallback not in servers:
            servers.append(fallback)
    return servers


async def _query_dns_udp_or_tcp(query: bytes, nameserver: str, timeout_sec: float = 2.5) -> bytes:
    """Forward a raw DNS query to `nameserver:53` via UDP with TCP fallback."""
    loop = asyncio.get_running_loop()

    def _sync_udp() -> bytes:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout_sec)
            sock.sendto(query, (nameserver, 53))
            data, _ = sock.recvfrom(4096)
            return data

    try:
        return await loop.run_in_executor(None, _sync_udp)
    except Exception:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(nameserver, 53), timeout=timeout_sec
        )
        try:
            writer.write(struct.pack(">H", len(query)) + query)
            await writer.drain()
            hdr = await asyncio.wait_for(reader.readexactly(2), timeout=timeout_sec)
            (resp_len,) = struct.unpack(">H", hdr)
            return await asyncio.wait_for(reader.readexactly(resp_len), timeout=timeout_sec)
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


async def _pipe_stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(32768)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except Exception:
        pass
    finally:
        with contextlib.suppress(Exception):
            writer.close()


class UsbNetworkRelay:
    """Local `127.0.0.1` TCP+DNS relay bridged into the phone via `adb reverse`."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 10808,
        nameservers: list[str] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._nameservers = nameservers or discover_host_nameservers()
        self._server: asyncio.Server | None = None
        self._active_writers: set[asyncio.StreamWriter] = set()

    @property
    def bound_port(self) -> int:
        if self._server is not None and self._server.sockets:
            return int(self._server.sockets[0].getsockname()[1])
        return self.port

    async def start(self) -> int:
        if self._server is None:
            self._server = await asyncio.start_server(
                self._handle_client,
                host=self.host,
                port=self.port,
            )
        return self.bound_port

    async def stop(self) -> None:
        for w in list(self._active_writers):
            with contextlib.suppress(Exception):
                w.close()
        self._active_writers.clear()
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), timeout=0.5)
            self._server = None

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._active_writers.add(writer)
        remote_writer: asyncio.StreamWriter | None = None
        try:
            header = await asyncio.wait_for(reader.readexactly(3), timeout=10.0)
            frame_type = header[0]
            (payload_len,) = struct.unpack(">H", header[1:3])
            if payload_len == 0 or payload_len > 8192:
                return
            payload = await asyncio.wait_for(reader.readexactly(payload_len), timeout=10.0)

            if frame_type == FRAME_TCP_CONNECT:
                target = payload.decode("ascii", errors="strict")
                host_part, port_str = target.rsplit(":", 1)
                target_port = int(port_str)
                try:
                    remote_reader, remote_writer = await asyncio.wait_for(
                        asyncio.open_connection(host_part, target_port),
                        timeout=10.0,
                    )
                except Exception:
                    writer.write(b"\x01")
                    await writer.drain()
                    return

                self._active_writers.add(remote_writer)
                writer.write(b"\x00")
                await writer.drain()
                await asyncio.gather(
                    _pipe_stream(reader, remote_writer),
                    _pipe_stream(remote_reader, writer),
                )

            elif frame_type == FRAME_DNS_QUERY:
                reply: bytes | None = None
                for ns in self._nameservers:
                    try:
                        reply = await _query_dns_udp_or_tcp(payload, ns)
                        if reply:
                            break
                    except Exception:
                        continue
                if reply is None:
                    writer.write(struct.pack(">H", 0))
                else:
                    writer.write(struct.pack(">H", len(reply)) + reply)
                await writer.drain()
        except Exception:
            pass
        finally:
            self._active_writers.discard(writer)
            if remote_writer is not None:
                self._active_writers.discard(remote_writer)
                with contextlib.suppress(Exception):
                    remote_writer.close()
            with contextlib.suppress(Exception):
                writer.close()
