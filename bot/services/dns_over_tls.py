# bot/services/dns_over_tls.py
"""Resolver DNS-over-TLS untuk BybitClient (opsional, via env DOT_DNS_HOST).

Buat VPS di region yang ISP-nya nge-racun DNS domain CEX (umum di ID):
set DOT_DNS_HOST=dot.tiar.app di .env, dan semua lookup domain exchange
dilewatin lewat DoT port 853 — gak bisa diracun ISP.

Ini hanya ganti NAME RESOLUTION. Kalau blokirnya level IP/region
(CloudFront 403 geo-block), DoT gak akan nolong — itu udah dites
langsung: IP PoP hasil tiar pun tetap 403 dari region yang ke-blok.
"""
import asyncio
import socket
import ssl
import struct
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_CACHE: Dict[str, List[str]] = {}
_CACHE_TTL_S = 300


class DoTResolver:
    """aiohttp resolver (implements .resolve) via DNS-over-TLS."""

    def __init__(self, server: str, port: int = 853, timeout: float = 8.0):
        self.server = server
        self.port = port
        self.timeout = timeout
        self._tls = ssl.create_default_context()

    def _query_ip(self, host: str) -> List[str]:
        tid = struct.pack(">H", int.from_bytes(b"\x13\x37", "big"))
        header = tid + struct.pack(">HHHHH", 0x0100, 1, 0, 0, 0)
        q = b"".join(bytes([len(p)]) + p.encode() for p in host.split(".")) + b"\x00"
        q += struct.pack(">HH", 1, 1)  # A, IN
        msg = header + q
        with socket.create_connection((self.server, self.port), timeout=self.timeout) as raw:
            s = self._tls.wrap_socket(raw, server_hostname=self.server)
            with s:
                s.sendall(struct.pack(">H", len(msg)) + msg)
                hdr = b""
                while len(hdr) < 2:
                    chunk = s.recv(2 - len(hdr))
                    if not chunk:
                        raise OSError("DoT: koneksi putus")
                    hdr += chunk
                need = struct.unpack(">H", hdr)[0]
                data = b""
                while len(data) < need:
                    chunk = s.recv(need - len(data))
                    if not chunk:
                        raise OSError("DoT: respons putus")
                    data += chunk
        ips, i = [], 12
        while data[i] != 0:
            i += data[i] + 1
        i += 5
        ancount = struct.unpack(">H", data[6:8])[0]
        for _ in range(ancount):
            if data[i] & 0xC0 == 0xC0:
                i += 2
            else:
                while data[i] != 0:
                    i += data[i] + 1
                i += 1
            typ, cls, ttl, rdlen = struct.unpack(">HHIH", data[i:i + 10])
            i += 10
            if typ == 1:
                ips.append(socket.inet_ntoa(data[i:i + 4]))
            i += rdlen
        if not ips:
            raise OSError(f"DoT: gak ada A record utk {host}")
        return ips

    async def resolve(self, host: str, port: int = 0, family: int = 0):
        cached = _CACHE.get(host)
        if cached:
            return [
                {"hostname": host, "host": ip, "port": port,
                 "family": socket.AF_INET, "proto": 0, "flags": 0}
                for ip in cached
            ]
        loop = asyncio.get_running_loop()
        ips = await asyncio.wait_for(
            loop.run_in_executor(None, self._query_ip, host),
            timeout=self.timeout + 2,
        )
        _CACHE[host] = ips
        return [
            {"hostname": host, "host": ip, "port": port,
             "family": socket.AF_INET, "proto": 0, "flags": 0}
            for ip in ips
        ]


def make_resolver(dot_host: Optional[str]):
    """Return DoTResolver kalau dot_host diisi, None kalau gak (pakai default OS)."""
    if not dot_host:
        return None
    logger.info("DNS-over-TLS aktif via %s", dot_host)
    return DoTResolver(dot_host)
