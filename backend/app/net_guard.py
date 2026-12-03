from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import urllib.parse
from typing import Optional

from .proxy_support import ProxyConfig, open_proxy_socket


class OutboundError(ValueError):
    """Raised when an outbound HTTP request violates SSRF/safety rules or fails."""

    def __init__(self, message: str, code: str = "network") -> None:
        super().__init__(message)
        self.code = code


# Explicit CIDR blocklist matching DaMail safe-fetch.ts
# Note: 198.18.0.0/15 is intentionally omitted to avoid breaking Clash/Surge fake-ip mode
_BLOCKED_V4 = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
]

_BLOCKED_V6 = [
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("100::/64"),
    ipaddress.ip_network("2001:db8::/32"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
]


_FAKE_IP_V4 = ipaddress.ip_network("198.18.0.0/15")


def _is_clash_fake_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(str(ip_str or "").strip().strip("[]"))
    except ValueError:
        return False
    return isinstance(addr, ipaddress.IPv4Address) and addr in _FAKE_IP_V4


def is_private_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(str(ip_str or "").strip().strip("[]"))
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        else:
            return any(addr in net for net in _BLOCKED_V6)
    return any(addr in net for net in _BLOCKED_V4)


def parse_outbound_url(
    url: str,
    *,
    https_only: bool = True,
    allow_private: bool = False,
) -> urllib.parse.ParseResult:
    cleaned = str(url or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme != "https" and (https_only or scheme != "http"):
        raise OutboundError(f"不支持的 URL 协议：{scheme or '(空)'}", "bad_url")
    if not parsed.hostname:
        raise OutboundError("URL 缺少有效主机名", "bad_url")
    if parsed.username or parsed.password:
        raise OutboundError("URL 不允许包含内嵌凭据", "bad_url")
    host = parsed.hostname.strip("[]")
    try:
        ipaddress.ip_address(host)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False
    if is_ip_literal and not allow_private and is_private_ip(host):
        raise OutboundError(f"{host} 是内网或保留地址，已拒绝访问", "blocked")
    return parsed


def resolve_public_ip(host: str, port: int, *, allow_private: bool = False) -> str:
    """Resolve DNS once and verify EVERY returned A/AAAA record is non-private."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise OutboundError(f"无法解析域名 {host}: {exc}", "network") from exc
    if not infos:
        raise OutboundError(f"域名 {host} 无可用 IP 地址", "network")
    ips: list[str] = []
    for family, _socktype, _proto, _canonname, sockaddr in infos:
        if family in (socket.AF_INET, socket.AF_INET6):
            ip = str(sockaddr[0])
            if not allow_private and is_private_ip(ip):
                raise OutboundError(f"{host} 解析到内网或保留地址 ({ip})，已拒绝访问", "blocked")
            if ip not in ips:
                ips.append(ip)
    if not ips:
        raise OutboundError(f"域名 {host} 无可用 IP 地址", "network")
    return ips[0]


def safe_fetch(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 8.0,
    max_bytes: int = 65536,
    https_only: bool = True,
    allow_private: bool = False,
    proxy: Optional[ProxyConfig] = None,
) -> tuple[int, dict[str, str], bytes]:
    """
    SSRF-hardened outbound HTTP/HTTPS request:
    - Direct mode pins the validated IP to prevent DNS rebinding.
    - Never follows HTTP 3xx redirects.
    - Enforces strict timeout and response byte cap.
    """
    parsed = parse_outbound_url(url, https_only=https_only, allow_private=allow_private)
    scheme = parsed.scheme.lower()
    host = parsed.hostname or ""
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    req_headers = {
        "Host": parsed.netloc,
        "User-Agent": "EasyMail",
        "Accept": "application/json",
        "Connection": "close",
    }
    if headers:
        req_headers.update(headers)
    if body is not None:
        req_headers["Content-Length"] = str(len(body))

    conn: Optional[http.client.HTTPConnection] = None
    try:
        if proxy is not None:
            proxy_target_host = host
            if not allow_private:
                # Resolve and pin validated public IP before opening proxy tunnel to close DNS rebinding window
                pinned_ip = resolve_public_ip(host, port, allow_private=False)
                if not _is_clash_fake_ip(pinned_ip):
                    proxy_target_host = pinned_ip
            raw_sock = open_proxy_socket(proxy, proxy_target_host, port, timeout=timeout)
            if scheme == "https":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(raw_sock, server_hostname=host)
            else:
                sock = raw_sock
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.sock = sock
        else:
            pinned_ip = resolve_public_ip(host, port, allow_private=allow_private)
            raw_sock = socket.create_connection((pinned_ip, port), timeout=timeout)
            if scheme == "https":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(raw_sock, server_hostname=host)
            else:
                sock = raw_sock
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.sock = sock

        conn.request(method.upper(), path, body=body, headers=req_headers)
        resp = conn.getresponse()
        status = int(resp.status)
        if 300 <= status < 400:
            raise OutboundError(f"禁止跟随外部重定向（HTTP {status}）", "blocked")

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = resp.read(min(8192, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise OutboundError(f"响应体积超出上限（{max_bytes} 字节）", "blocked")
            chunks.append(chunk)

        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return status, resp_headers, b"".join(chunks)
    except OutboundError:
        raise
    except TimeoutError as exc:
        raise OutboundError(f"请求超时（{int(timeout)} 秒）", "timeout") from exc
    except Exception as exc:
        raise OutboundError(f"外部请求失败: {exc}", "network") from exc
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
