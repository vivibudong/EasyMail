from __future__ import annotations

import base64
import contextlib
import http.client
import imaplib
import re
import socket
import ssl
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator, Optional

import socks

_PROXY_LOCAL = threading.local()


def get_current_proxy() -> Optional["ProxyConfig"]:
    return getattr(_PROXY_LOCAL, "proxy", None)


@contextlib.contextmanager
def use_proxy(proxy: Optional["ProxyConfig"]) -> Iterator[None]:
    previous = getattr(_PROXY_LOCAL, "proxy", None)
    _PROXY_LOCAL.proxy = proxy
    try:
        yield
    finally:
        _PROXY_LOCAL.proxy = previous

PROXY_PROTOCOLS = ("http", "https", "socks5", "socks4")
_HOST_RE = re.compile(r"^[A-Za-z0-9._:\[\]-]+$")
_TARGET_RE = re.compile(r"^([A-Za-z0-9._-]+|\[[0-9a-fA-F:]+\]):(\d{1,5})$")


@dataclass
class ProxyConfig:
    id: int
    name: str
    protocol: str
    host: str
    port: int
    username: str = ""
    password: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_public_dict(self, account_count: int = 0) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "protocol": self.protocol,
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "has_password": bool(self.password),
            "account_count": account_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def validate_proxy_fields(
    *,
    name: str,
    protocol: str,
    host: str,
    port: int,
    username: str = "",
    password: str = "",
) -> dict[str, Any]:
    clean_name = str(name or "").strip()
    if not clean_name or len(clean_name) > 100:
        raise ValueError("代理名称不能为空且不超过 100 个字符")
    clean_proto = str(protocol or "").strip().lower()
    if clean_proto not in PROXY_PROTOCOLS:
        raise ValueError(f"不支持的代理协议：{clean_proto}（仅支持 http/https/socks5/socks4）")
    clean_host = str(host or "").strip()
    if not clean_host or len(clean_host) > 255 or not _HOST_RE.match(clean_host):
        raise ValueError("代理主机地址格式不正确")
    try:
        clean_port = int(port)
    except Exception as exc:
        raise ValueError("代理端口必须是 1-65535 之间的整数") from exc
    if not (1 <= clean_port <= 65535):
        raise ValueError("代理端口必须在 1-65535 之间")
    clean_user = str(username or "").strip()[:255]
    clean_pass = str(password or "")[:500]
    return {
        "name": clean_name,
        "protocol": clean_proto,
        "host": clean_host,
        "port": clean_port,
        "username": clean_user,
        "password": clean_pass,
    }


def _read_http_connect_response(sock: socket.socket, max_bytes: int = 16384) -> str:
    """Read HTTP CONNECT response byte-by-byte until CRLFCRLF to avoid over-reading into TLS stream."""
    buf = bytearray()
    while len(buf) < max_bytes:
        ch = sock.recv(1)
        if not ch:
            break
        buf.extend(ch)
        if buf.endswith(b"\r\n\r\n"):
            break
    if not buf.endswith(b"\r\n\r\n"):
        raise OSError("代理返回的 CONNECT 响应头不完整或过长")
    return buf.decode("latin-1", errors="replace")


def open_proxy_socket(
    proxy: ProxyConfig,
    dest_host: str,
    dest_port: int,
    timeout: float = 15.0,
) -> socket.socket:
    proto = proxy.protocol.lower()
    proxy_host = proxy.host.strip("[]")
    proxy_port = int(proxy.port)
    username = proxy.username or None
    password = proxy.password if username else None

    if proto in {"socks5", "socks4"}:
        sock = socks.socksocket()
        sock.settimeout(timeout)
        sock_type = socks.SOCKS5 if proto == "socks5" else socks.SOCKS4
        sock.set_proxy(
            proxy_type=sock_type,
            addr=proxy_host,
            port=proxy_port,
            rdns=True,
            username=username,
            password=password,
        )
        try:
            sock.connect((dest_host, int(dest_port)))
            return sock
        except Exception:
            sock.close()
            raise

    if proto in {"http", "https"}:
        raw_sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
        sock: socket.socket = raw_sock
        try:
            if proto == "https":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(raw_sock, server_hostname=proxy_host)
            sock.settimeout(timeout)
            target_authority = f"[{dest_host}]:{dest_port}" if ":" in dest_host else f"{dest_host}:{dest_port}"
            headers = [
                f"CONNECT {target_authority} HTTP/1.1",
                f"Host: {target_authority}",
                "Proxy-Connection: Keep-Alive",
            ]
            if username:
                token = base64.b64encode(f"{username}:{password or ''}".encode("utf-8")).decode("ascii")
                headers.append(f"Proxy-Authorization: Basic {token}")
            sock.sendall(("\r\n".join(headers) + "\r\n\r\n").encode("ascii"))
            response_text = _read_http_connect_response(sock)
            status_line = response_text.split("\r\n", 1)[0]
            parts = status_line.split(" ", 2)
            status_code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
            if status_code == 407:
                raise OSError("代理认证失败（407），请检查用户名和密码")
            if status_code != 200:
                raise OSError(f"代理拒绝 CONNECT 隧道：{status_line}")
            return sock
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise

    raise ValueError(f"不支持的代理协议：{proto}")


class ProxiedIMAP4_SSL(imaplib.IMAP4_SSL):
    """IMAP4_SSL client that tunnels TCP through an HTTP/HTTPS/SOCKS4/SOCKS5 proxy."""

    def __init__(
        self,
        host: str = "",
        port: int = imaplib.IMAP4_SSL_PORT,
        *,
        proxy: ProxyConfig,
        ssl_context: Optional[ssl.SSLContext] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self._proxy = proxy
        super().__init__(
            host=host,
            port=port,
            ssl_context=ssl_context or ssl.create_default_context(),
            timeout=timeout,
        )

    def _create_socket(self, timeout: Optional[float]) -> socket.socket:
        effective_timeout = float(timeout if timeout is not None else 15.0)
        tunnel = open_proxy_socket(self._proxy, self.host, self.port, timeout=effective_timeout)
        return self.ssl_context.wrap_socket(tunnel, server_hostname=self.host)


def _make_proxied_http_connection_cls(proxy: ProxyConfig):
    class _ProxiedHTTPConnection(http.client.HTTPConnection):
        def connect(self) -> None:
            self.sock = open_proxy_socket(
                proxy,
                self.host,
                self.port,
                timeout=float(self.timeout or 20.0),
            )

    return _ProxiedHTTPConnection


def _make_proxied_https_connection_cls(proxy: ProxyConfig):
    class _ProxiedHTTPSConnection(http.client.HTTPSConnection):
        def connect(self) -> None:
            tunnel = open_proxy_socket(
                proxy,
                self.host,
                self.port,
                timeout=float(self.timeout or 20.0),
            )
            ctx = getattr(self, "_context", None) or ssl.create_default_context()
            self.sock = ctx.wrap_socket(tunnel, server_hostname=self.host)

    return _ProxiedHTTPSConnection


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_imap_ssl(
    host: str,
    port: int,
    *,
    timeout: float = 15.0,
    proxy: Optional[ProxyConfig] = None,
) -> imaplib.IMAP4_SSL:
    active_proxy = proxy if proxy is not None else get_current_proxy()
    if active_proxy is not None:
        return ProxiedIMAP4_SSL(host, port, proxy=active_proxy, timeout=timeout)
    return imaplib.IMAP4_SSL(host, port, timeout=timeout)


def proxy_urlopen(
    request: urllib.request.Request | str,
    *,
    timeout: float = 20.0,
    proxy: Optional[ProxyConfig] = None,
    follow_redirects: bool = True,
):
    active_proxy = proxy if proxy is not None else get_current_proxy()
    if active_proxy is None and follow_redirects:
        return urllib.request.urlopen(request, timeout=timeout)

    handlers: list[Any] = []
    if active_proxy is not None:
        http_cls = _make_proxied_http_connection_cls(active_proxy)
        https_cls = _make_proxied_https_connection_cls(active_proxy)

        class _ProxiedHTTPHandler(urllib.request.HTTPHandler):
            def http_open(self, req):
                return self.do_open(http_cls, req)

        class _ProxiedHTTPSHandler(urllib.request.HTTPSHandler):
            def https_open(self, req):
                return self.do_open(https_cls, req)

        handlers.extend([_ProxiedHTTPHandler(), _ProxiedHTTPSHandler()])

    if not follow_redirects:
        handlers.append(_NoRedirectHandler())

    opener = urllib.request.build_opener(*handlers)
    return opener.open(request, timeout=timeout)


def describe_proxy_error(exc: Exception) -> str:
    text = str(exc or "").strip()
    lower = text.lower()
    if "connection refused" in lower or "econnrefused" in lower:
        return "代理拒绝连接，请检查代理地址和端口"
    if "name or service not known" in lower or "nodename nor servname" in lower or "getaddrinfo" in lower:
        return "无法解析代理主机地址"
    if "timed out" in lower or "timeout" in lower:
        return "连接超时：代理或目标服务器无响应"
    if "authentication" in lower or "407" in lower:
        return "代理认证失败，请检查用户名和密码"
    return text or "代理连接失败"


def test_proxy_connection(
    proxy: ProxyConfig,
    target: str = "imap-mail.outlook.com:993",
    timeout: float = 10.0,
) -> dict[str, Any]:
    cleaned = str(target or "").strip() or "imap-mail.outlook.com:993"
    match = _TARGET_RE.match(cleaned)
    if not match:
        return {"ok": False, "error": "目标地址格式应为 主机:端口，例如 imap-mail.outlook.com:993"}
    dest_host = match.group(1).strip("[]")
    dest_port = int(match.group(2))
    if not (1 <= dest_port <= 65535):
        return {"ok": False, "error": "目标端口无效"}
    started = time.perf_counter()
    try:
        sock = open_proxy_socket(proxy, dest_host, dest_port, timeout=timeout)
        try:
            sock.close()
        except Exception:
            pass
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return {"ok": True, "ms": elapsed_ms, "target": f"{dest_host}:{dest_port}"}
    except Exception as exc:
        return {"ok": False, "error": describe_proxy_error(exc)}
