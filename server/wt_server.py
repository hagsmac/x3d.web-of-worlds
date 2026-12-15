"""Web of Worlds — local WebTransport (HTTP/3) echo + relay server.

Why this exists: GitHub Pages is static hosting, so it cannot terminate
HTTP/3 / QUIC. To show WebTransport for real, run this on your machine:

    ~/.venvs/wow-wt/bin/python -I server/wt_server.py --port 4433

It serves two things on the same port number:
  * UDP 4433  : WebTransport sessions at https://127.0.0.1:4433/wt
  * TCP 4433  : plain HTTP GET /hash -> {"sha256": [...], "expires": ...}
                so the page can pin the self-signed certificate with
                `serverCertificateHashes` (no CA, no browser flags).

Behaviour per session:
  * datagram in   -> echoed back to the sender (with server receive time),
                     and relayed to every *other* connected session.
  * bidi stream   -> echoed back on the same stream (reliable path).
  * server push   -> one unidirectional stream per second carrying a tick,
                     so traffic is initiated by the server too.

Chrome rule for serverCertificateHashes: ECDSA key, validity <= 14 days.
A new certificate is minted on every start.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import time

from aioquic.asyncio import QuicConnectionProtocol, serve
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import (
    DatagramReceived,
    H3Event,
    HeadersReceived,
    WebTransportStreamDataReceived,
)
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ConnectionTerminated, ProtocolNegotiated, QuicEvent
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import ipaddress

SESSIONS: dict[int, "WTProtocol"] = {}  # session key -> protocol
_next_key = 0


def make_cert(days: int = 10):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "web-of-worlds-local")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    der = cert.public_bytes(serialization.Encoding.DER)
    return cert, key, hashlib.sha256(der).digest(), now + dt.timedelta(days=days)


class WTProtocol(QuicConnectionProtocol):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.h3: H3Connection | None = None
        self.session_id: int | None = None
        self.key: int | None = None
        self.tick_task: asyncio.Task | None = None
        self.streams: dict[int, bytearray] = {}

    def quic_event_received(self, event: QuicEvent) -> None:
        if isinstance(event, ConnectionTerminated):
            self._drop("terminated")
            return
        if isinstance(event, ProtocolNegotiated) and event.alpn_protocol in H3_ALPN:
            self.h3 = H3Connection(self._quic, enable_webtransport=True)
        if self.h3 is not None:
            for h3e in self.h3.handle_event(event):
                self._h3_event(h3e)

    def _h3_event(self, e: H3Event) -> None:
        global _next_key
        if isinstance(e, HeadersReceived):
            h = dict(e.headers)
            if h.get(b":method") == b"CONNECT" and h.get(b":protocol") == b"webtransport":
                path = h.get(b":path", b"")
                if path.split(b"?")[0] != b"/wt":
                    self._respond(e.stream_id, 404, end=True)
                    return
                self.session_id = e.stream_id
                _next_key += 1
                self.key = _next_key
                SESSIONS[self.key] = self
                self._respond(e.stream_id, 200)
                self.tick_task = asyncio.ensure_future(self._ticker())
                print(f"[wt] session #{self.key} open ({len(SESSIONS)} live)")
            else:
                self._respond(e.stream_id, 400, end=True)
        elif isinstance(e, DatagramReceived) and e.stream_id == self.session_id:
            self._on_datagram(e.data)
        elif isinstance(e, WebTransportStreamDataReceived) and e.session_id == self.session_id:
            buf = self.streams.setdefault(e.stream_id, bytearray())
            buf.extend(e.data)
            if e.stream_ended:
                data = bytes(self.streams.pop(e.stream_id))
                # bidi stream ids from the client have bit 0x2 clear
                if e.stream_id & 0x2 == 0:
                    reply = self._stamp(data, "stream-echo")
                    self._quic.send_stream_data(e.stream_id, reply, end_stream=True)
                    self.transmit()

    def _respond(self, stream_id: int, status: int, end: bool = False) -> None:
        assert self.h3 is not None
        self.h3.send_headers(
            stream_id,
            [(b":status", str(status).encode()), (b"sec-webtransport-http3-draft", b"draft02")],
            end_stream=end,
        )
        self.transmit()

    @staticmethod
    def _stamp(data: bytes, kind: str, **extra) -> bytes:
        try:
            msg = json.loads(data)
        except Exception:
            msg = {"raw": data.decode("utf-8", "replace")[:200]}
        msg.update({"echo": kind, "srvT": time.time() * 1000, **extra})
        return json.dumps(msg).encode()

    def _on_datagram(self, data: bytes) -> None:
        assert self.h3 is not None and self.session_id is not None
        self.h3.send_datagram(self.session_id, self._stamp(data, "dgram-echo", peers=len(SESSIONS)))
        self.transmit()
        # relay to other tabs/machines connected to this server
        for k, other in list(SESSIONS.items()):
            if k != self.key and other.h3 and other.session_id is not None:
                try:
                    other.h3.send_datagram(other.session_id, self._stamp(data, "relay", fromSession=self.key))
                    other.transmit()
                except Exception:
                    other._drop("send failed")

    async def _ticker(self) -> None:
        n = 0
        while self.session_id is not None:
            await asyncio.sleep(1.0)
            n += 1
            try:
                assert self.h3 is not None
                sid = self.h3.create_webtransport_stream(self.session_id, is_unidirectional=True)
                body = json.dumps({"type": "tick", "n": n, "srvT": time.time() * 1000, "peers": len(SESSIONS)})
                self._quic.send_stream_data(sid, body.encode(), end_stream=True)
                self.transmit()
            except Exception:
                break

    def _drop(self, why: str) -> None:
        if self.key in SESSIONS:
            SESSIONS.pop(self.key, None)
            print(f"[wt] session #{self.key} {why} ({len(SESSIONS)} live)")
        self.session_id = None
        if self.tick_task:
            self.tick_task.cancel()
            self.tick_task = None

    def connection_lost(self, exc) -> None:
        self._drop("closed")
        super().connection_lost(exc)


async def hash_endpoint(port: int, digest: bytes, expires: dt.datetime) -> None:
    body = json.dumps({"sha256": list(digest), "expires": expires.isoformat(), "url": f"https://127.0.0.1:{port}/wt"}).encode()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        except Exception:
            writer.close()
            return
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Access-Control-Allow-Origin: *\r\nCache-Control: no-store\r\n"
            + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    await asyncio.start_server(handle, "127.0.0.1", port)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=4433)
    args = ap.parse_args()

    cert, key, digest, expires = make_cert()
    cfg = QuicConfiguration(is_client=False, alpn_protocols=H3_ALPN, max_datagram_frame_size=65536)
    cfg.certificate = cert
    cfg.private_key = key

    await serve("127.0.0.1", args.port, configuration=cfg, create_protocol=WTProtocol)
    await hash_endpoint(args.port, digest, expires)
    print(f"[wt] WebTransport on https://127.0.0.1:{args.port}/wt (UDP)")
    print(f"[wt] cert hash on   http://127.0.0.1:{args.port}/hash (TCP)  sha256={digest.hex()[:16]}…")
    await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
