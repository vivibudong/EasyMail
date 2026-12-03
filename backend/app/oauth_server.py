from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Optional

import jwt
from fastapi import HTTPException, Request

from .config import config
from .crypto import mask_secret
from .net_guard import OutboundError, parse_outbound_url, safe_fetch
from .storage import SqliteStorage

MCP_OAUTH_SETTINGS_KEY = "mcp_oauth"
OAUTH_CSRF_COOKIE = "em_oauth_csrf"
OAUTH_INTERACTION_PATH = "/oauth/interaction"
_STATIC_CLIENT_ID_RE = re.compile(r"^[\w.:-]{3,120}$")

OAUTH_SCOPES: dict[str, dict[str, str]] = {
    "mail:read": {
        "label": "读取邮件与验证码",
        "tag_class": "tag-read",
        "tag_text": "只读",
        "description": "查看授权范围内的邮箱列表、分组标签、搜索和阅读邮件、提取验证码与统计概览。",
    },
    "mail:receive": {
        "label": "触发收件任务",
        "tag_class": "tag-write",
        "tag_text": "可收件",
        "description": "触发授权范围内指定邮箱或分组立即通过快通道拉取新邮件。",
    },
    "mail:organize": {
        "label": "标记已读与星标",
        "tag_class": "tag-write",
        "tag_text": "可整理",
        "description": "标记授权范围内邮件的已读/未读和星标状态。绝不永久删除邮件，也不支持发信。",
    },
}

RESOURCE_SCOPES = tuple(OAUTH_SCOPES.keys())
ALL_ADVERTISED_SCOPES = (*RESOURCE_SCOPES, "offline_access")
PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _b64url_sha256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _canonical_url(raw: str) -> Optional[str]:
    text = str(raw or "").strip()
    if not text:
        return None
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.fragment or parsed.query:
        return None
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    netloc = host if (port is None or default_port) else f"{host}:{port}"
    path = parsed.path.rstrip("/")
    return f"{scheme}://{netloc}{path}"


def _is_localhost_url(raw: str) -> bool:
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _assert_client_url(raw: str, label: str) -> str:
    cleaned = str(raw or "").strip()
    parsed = urllib.parse.urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{label} 必须是有效的 URL：{cleaned}")
    if parsed.fragment:
        raise ValueError(f"{label} 不能包含 # 片段：{cleaned}")
    if scheme != "https" and not _is_localhost_url(cleaned):
        raise ValueError(f"{label} 除本机调试外必须使用 HTTPS：{cleaned}")
    return cleaned


def _quote_www_auth(value: str) -> str:
    safe = re.sub(r'[^\x20-\x7e]|["\\]', "", str(value or ""))
    return f'"{safe}"'


@dataclass
class OAuthRateLimiter:
    _lock: threading.Lock
    _buckets: dict[str, tuple[int, float]]

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets = {}

    def check(self, bucket: str, client_ip: str, max_requests: int, window_sec: float = 60.0) -> bool:
        now = time.time()
        key = f"{bucket}:{client_ip}"
        with self._lock:
            entry = self._buckets.get(key)
            if not entry or entry[1] <= now:
                self._buckets[key] = (1, now + window_sec)
                if len(self._buckets) > 5000:
                    stale = [k for k, (_, until) in self._buckets.items() if until <= now]
                    for k in stale:
                        self._buckets.pop(k, None)
                return False
            next_count = entry[0] + 1
            self._buckets[key] = (next_count, entry[1])
            return next_count > max_requests


class McpOAuthManager:
    """
    Self-contained OAuth 2.1 Authorization Server for MCP clients
    (Meta Muse, ChatGPT dots, Claude Duet, Grok Bot, etc.).
    """

    def __init__(self, storage: SqliteStorage) -> None:
        self.storage = storage
        self._lock = threading.RLock()
        self._cimd_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._jwks_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._used_jti: dict[str, float] = {}
        self.rate_limiter = OAuthRateLimiter()
        self._settings = self._load_settings()

    # ---- Settings Persistence ----

    def _default_settings(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "public_url": config.public_url or "",
            "clients": [],
            "fetch_proxy_id": None,
            "scope_challenge": "http",
        }

    def _load_settings(self) -> dict[str, Any]:
        saved = self.storage.load_json_setting(MCP_OAUTH_SETTINGS_KEY)
        if not saved:
            return self._default_settings()
        merged = self._default_settings()
        merged["enabled"] = bool(saved.get("enabled", False))
        merged["public_url"] = str(saved.get("public_url", config.public_url) or config.public_url).strip().rstrip("/")
        merged["fetch_proxy_id"] = int(saved["fetch_proxy_id"]) if saved.get("fetch_proxy_id") else None
        challenge = str(saved.get("scope_challenge", "http") or "http").strip().lower()
        merged["scope_challenge"] = challenge if challenge in {"http", "tool"} else "http"
        clients: list[dict[str, Any]] = []
        for raw in saved.get("clients", []) if isinstance(saved.get("clients"), list) else []:
            if not isinstance(raw, dict):
                continue
            ctype = str(raw.get("type", "static") or "static").strip().lower()
            cid = str(raw.get("client_id", "") or "").strip()
            if not cid or ctype not in {"static", "cimd"}:
                continue
            secret_enc = str(raw.get("client_secret_enc", "") or "")
            secret_plain = ""
            if secret_enc:
                try:
                    secret_plain = self.storage.crypto.decrypt_secret(
                        secret_enc,
                        aad=f"mcp_oauth:client:{cid}:secret",
                    )
                except Exception:
                    secret_plain = ""
            redirects = [str(u).strip() for u in (raw.get("redirect_uris") or []) if str(u).strip()]
            clients.append(
                {
                    "type": ctype,
                    "client_id": cid,
                    "name": str(raw.get("name", "") or "").strip()[:100],
                    "redirect_uris": redirects,
                    "client_secret": secret_plain,
                }
            )
        merged["clients"] = clients
        return merged

    def is_enabled(self) -> bool:
        with self._lock:
            return bool(self._settings.get("enabled")) and bool(self._effective_issuer())

    def _effective_issuer(self) -> str:
        raw = str(self._settings.get("public_url") or config.public_url or "").strip().rstrip("/")
        if not raw:
            return ""
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return ""
        # Issuer must be origin-only (scheme://host[:port]) without path
        return f"{parsed.scheme.lower()}://{parsed.netloc}"

    def issuer_url(self) -> str:
        with self._lock:
            return self._effective_issuer()

    def resource_url(self) -> str:
        issuer = self.issuer_url()
        return f"{issuer}/mcp" if issuer else ""

    def resource_metadata_url(self) -> str:
        issuer = self.issuer_url()
        return f"{issuer}/.well-known/oauth-protected-resource/mcp" if issuer else ""

    def scope_challenge_mode(self) -> str:
        with self._lock:
            return str(self._settings.get("scope_challenge") or "http")

    def get_admin_settings(self) -> dict[str, Any]:
        with self._lock:
            issuer = self._effective_issuer()
            public_clients = [
                {
                    "type": c["type"],
                    "client_id": c["client_id"],
                    "name": c.get("name", ""),
                    "redirect_uris": list(c.get("redirect_uris", [])),
                    "has_client_secret": bool(c.get("client_secret")),
                    "client_secret_masked": mask_secret(c.get("client_secret", "")),
                }
                for c in self._settings.get("clients", [])
            ]
            return {
                "enabled": bool(self._settings.get("enabled")),
                "public_url": self._settings.get("public_url", ""),
                "issuer": issuer,
                "resource": f"{issuer}/mcp" if issuer else "",
                "resource_metadata": f"{issuer}/.well-known/oauth-protected-resource/mcp" if issuer else "",
                "fetch_proxy_id": self._settings.get("fetch_proxy_id"),
                "scope_challenge": self._settings.get("scope_challenge", "http"),
                "clients": public_clients,
                "scopes": [
                    {"name": name, "label": info["label"], "description": info["description"]}
                    for name, info in OAUTH_SCOPES.items()
                ],
                "access_token_ttl_sec": config.mcp_oauth_access_token_ttl,
                "refresh_token_ttl_sec": config.mcp_oauth_refresh_token_ttl,
            }

    def save_admin_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        enabled = bool(payload.get("enabled", False))
        raw_public_url = str(payload.get("public_url", "") or "").strip().rstrip("/")
        if raw_public_url:
            parsed = urllib.parse.urlparse(raw_public_url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
                raise ValueError("对外访问地址（PUBLIC_URL）格式无效，例如 https://mail.example.com")
            if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                raise ValueError("对外访问地址不能包含路径或参数，只需填协议与域名（例如 https://mail.example.com）")
            if parsed.scheme.lower() != "https" and not _is_localhost_url(raw_public_url):
                raise ValueError("除本机调试外，对外访问地址必须使用 HTTPS")
            raw_public_url = f"{parsed.scheme.lower()}://{parsed.netloc}"
        elif enabled:
            fallback = (config.public_url or "").strip().rstrip("/")
            if not fallback:
                raise ValueError("启用 MCP OAuth 前请先填写对外 HTTPS 访问地址（如 https://mail.example.com）")
            raw_public_url = fallback

        raw_proxy_id = payload.get("fetch_proxy_id")
        fetch_proxy_id: Optional[int] = None
        if raw_proxy_id not in (None, "", 0, "0"):
            fetch_proxy_id = int(raw_proxy_id)
            if not self.storage.get_proxy(fetch_proxy_id):
                raise ValueError("所选抓取代理不存在")

        challenge = str(payload.get("scope_challenge", "http") or "http").strip().lower()
        if challenge not in {"http", "tool"}:
            challenge = "http"

        raw_clients = payload.get("clients", [])
        if not isinstance(raw_clients, list):
            raise ValueError("clients 格式无效")
        if len(raw_clients) > 30:
            raise ValueError("最多支持配置 30 个 OAuth 客户端")

        with self._lock:
            existing_map = {c["client_id"]: c for c in self._settings.get("clients", [])}

        normalized_clients: list[dict[str, Any]] = []
        persisted_clients: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        for item in raw_clients:
            if not isinstance(item, dict):
                continue
            ctype = str(item.get("type", "static") or "static").strip().lower()
            if ctype not in {"static", "cimd"}:
                raise ValueError(f"不支持的客户端类型：{ctype}")
            cid = str(item.get("client_id", "") or "").strip()
            if not cid:
                raise ValueError("Client ID 不能为空")
            if ctype == "cimd":
                cid = _assert_client_url(cid, "CIMD Client ID")
            else:
                if not _STATIC_CLIENT_ID_RE.match(cid):
                    raise ValueError(f"预注册 Client ID 仅支持字母、数字、. _ - :（3~120 字符）：{cid}")
            if cid in seen_ids:
                raise ValueError(f"客户端重复：{cid}")
            seen_ids.add(cid)

            raw_redirects = item.get("redirect_uris") or []
            if not isinstance(raw_redirects, list):
                raise ValueError(f"客户端 {cid} 的 redirect_uris 格式无效")
            redirects: list[str] = []
            for uri in raw_redirects:
                clean_uri = str(uri or "").strip()
                if not clean_uri:
                    continue
                _assert_client_url(clean_uri, f"客户端 {cid} 的回调地址")
                if clean_uri not in redirects:
                    redirects.append(clean_uri)
            if not redirects:
                raise ValueError(f"客户端 {cid} 至少需要配置一个回调地址")

            name = str(item.get("name", "") or "").strip()[:100]
            prev_secret = existing_map.get(cid, {}).get("client_secret", "")
            if ctype == "cimd" or item.get("clear_client_secret"):
                secret_plain = ""
            else:
                incoming_secret = str(item.get("client_secret", "") or "").strip()
                if incoming_secret and incoming_secret != mask_secret(prev_secret):
                    secret_plain = incoming_secret[:256]
                else:
                    secret_plain = prev_secret

            secret_enc = (
                self.storage.crypto.encrypt_secret(secret_plain, aad=f"mcp_oauth:client:{cid}:secret")
                if secret_plain
                else ""
            )
            normalized_clients.append(
                {
                    "type": ctype,
                    "client_id": cid,
                    "name": name,
                    "redirect_uris": redirects,
                    "client_secret": secret_plain,
                }
            )
            persisted_clients.append(
                {
                    "type": ctype,
                    "client_id": cid,
                    "name": name,
                    "redirect_uris": redirects,
                    "client_secret_enc": secret_enc,
                }
            )

        to_store = {
            "enabled": enabled,
            "public_url": raw_public_url,
            "fetch_proxy_id": fetch_proxy_id,
            "scope_challenge": challenge,
            "clients": persisted_clients,
        }
        self.storage.save_json_setting(MCP_OAUTH_SETTINGS_KEY, to_store)
        with self._lock:
            self._settings = {
                "enabled": enabled,
                "public_url": raw_public_url,
                "fetch_proxy_id": fetch_proxy_id,
                "scope_challenge": challenge,
                "clients": normalized_clients,
            }
            self._cimd_cache.clear()
            self._jwks_cache.clear()
        return self.get_admin_settings()

    # ---- Discovery Metadata (RFC 9728 & RFC 8414) ----

    def protected_resource_metadata(self) -> dict[str, Any]:
        issuer = self.issuer_url()
        resource = self.resource_url()
        return {
            "resource": resource,
            "authorization_servers": [issuer],
            "scopes_supported": list(RESOURCE_SCOPES),
            "bearer_methods_supported": ["header"],
            "resource_name": config.app_name,
        }

    def authorization_server_metadata(self) -> dict[str, Any]:
        issuer = self.issuer_url()
        with self._lock:
            has_cimd = any(c["type"] == "cimd" for c in self._settings.get("clients", []))
        meta: dict[str, Any] = {
            "issuer": issuer,
            "authorization_endpoint": f"{issuer}/oauth/authorize",
            "token_endpoint": f"{issuer}/oauth/token",
            "revocation_endpoint": f"{issuer}/oauth/revoke",
            "jwks_uri": f"{issuer}/oauth/jwks",
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": [
                "none",
                "client_secret_post",
                "client_secret_basic",
                "private_key_jwt",
            ],
            "token_endpoint_auth_signing_alg_values_supported": [
                "RS256", "RS384", "RS512",
                "PS256", "PS384", "PS512",
                "ES256", "ES384", "ES512",
                "EdDSA",
            ],
            "scopes_supported": list(ALL_ADVERTISED_SCOPES),
            "authorization_response_iss_parameter_supported": True,
            "revocation_endpoint_auth_methods_supported": [
                "none",
                "client_secret_post",
                "client_secret_basic",
                "private_key_jwt",
            ],
        }
        if has_cimd:
            meta["client_id_metadata_document_supported"] = True
        return meta

    def jwks_document(self) -> dict[str, Any]:
        return {"keys": [self.storage.crypto.derive_oauth_ed25519_public_jwk()]}

    def challenge_401(self, *, error: str = "", description: str = "") -> str:
        parts: list[str] = []
        meta_url = self.resource_metadata_url()
        if meta_url:
            parts.append(f"resource_metadata={_quote_www_auth(meta_url)}")
        parts.append(f"scope={_quote_www_auth(' '.join(RESOURCE_SCOPES))}")
        if error:
            parts.append(f"error={_quote_www_auth(error)}")
        if description:
            parts.append(f"error_description={_quote_www_auth(description)}")
        return f"Bearer {', '.join(parts)}"

    def challenge_403(self, scopes: list[str], description: str) -> str:
        parts = [
            'error="insufficient_scope"',
            f"scope={_quote_www_auth(' '.join(scopes))}",
        ]
        meta_url = self.resource_metadata_url()
        if meta_url:
            parts.append(f"resource_metadata={_quote_www_auth(meta_url)}")
        parts.append(f"error_description={_quote_www_auth(description)}")
        return f"Bearer {', '.join(parts)}"

    # ---- Client Lookup & CIMD Inspection ----

    def find_allowed_client(self, client_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            for item in self._settings.get("clients", []):
                if item["client_id"] == client_id:
                    return dict(item)
        return None

    def _get_fetch_proxy(self, override_proxy_id: Optional[int] = None):
        pid = override_proxy_id if override_proxy_id is not None else self._settings.get("fetch_proxy_id")
        if not pid:
            return None
        proxy = self.storage.get_proxy(int(pid))
        if not proxy:
            raise ValueError(f"指定的抓取代理（ID={pid}）不存在")
        return proxy

    def inspect_cimd_client(self, client_id_url: str, proxy_id: Optional[int] = None) -> dict[str, Any]:
        cleaned = _assert_client_url(client_id_url, "Client ID")
        parsed = parse_outbound_url(cleaned, https_only=not _is_localhost_url(cleaned), allow_private=_is_localhost_url(cleaned))
        proxy = self._get_fetch_proxy(proxy_id)
        status, _headers, body = safe_fetch(
            cleaned,
            headers={"Accept": "application/json"},
            timeout=10.0,
            max_bytes=16 * 1024,
            https_only=parsed.scheme.lower() == "https",
            allow_private=_is_localhost_url(cleaned),
            proxy=proxy,
        )
        if status != 200:
            raise ValueError(f"读取客户端元数据失败：HTTP {status}")
        try:
            doc = json.loads(body.decode("utf-8"))
        except Exception as exc:
            raise ValueError("客户端元数据返回的不是有效 JSON") from exc
        if not isinstance(doc, dict):
            raise ValueError("客户端元数据根对象必须是 JSON 对象")

        problems: list[str] = []
        if doc.get("client_id") != cleaned:
            problems.append("文档里的 client_id 与元数据 URL 不一致")
        auth_method = str(doc.get("token_endpoint_auth_method") or "none").strip()
        if auth_method not in {"none", "private_key_jwt"}:
            problems.append(f"不支持的客户端认证方式：{auth_method}")
        if "client_secret" in doc:
            problems.append("CIMD 文档不允许包含 client_secret")
        raw_redirects = doc.get("redirect_uris")
        redirect_uris = [str(u).strip() for u in raw_redirects if isinstance(u, str) and str(u).strip()] if isinstance(raw_redirects, list) else []
        if not redirect_uris:
            problems.append("文档缺少 redirect_uris")
        jwks_uri = str(doc.get("jwks_uri") or "").strip() or None
        if jwks_uri:
            jwks_parsed = urllib.parse.urlparse(jwks_uri)
            if (jwks_parsed.scheme.lower(), jwks_parsed.netloc.lower()) != (parsed.scheme.lower(), parsed.netloc.lower()):
                problems.append("jwks_uri 与 client_id 不同源，出于安全策略将被拒绝")
        client_name = str(doc.get("client_name") or "").strip()[:100] or None
        return {
            "client_id": cleaned,
            "client_name": client_name,
            "redirect_uris": redirect_uris,
            "auth_method": auth_method,
            "jwks_uri": jwks_uri,
            "jwks": doc.get("jwks") if isinstance(doc.get("jwks"), dict) else None,
            "problems": problems,
        }

    def _get_cimd_doc_cached(self, client_id_url: str) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cached = self._cimd_cache.get(client_id_url)
            if cached and cached[0] > now:
                return cached[1]
        doc = self.inspect_cimd_client(client_id_url)
        if doc["problems"]:
            raise ValueError("；".join(doc["problems"]))
        with self._lock:
            self._cimd_cache[client_id_url] = (now + 600.0, doc)
        return doc

    def _get_cimd_jwks(self, client_id_url: str, doc: dict[str, Any]) -> dict[str, Any]:
        if isinstance(doc.get("jwks"), dict) and isinstance(doc["jwks"].get("keys"), list):
            return doc["jwks"]
        jwks_uri = doc.get("jwks_uri")
        if not jwks_uri:
            raise ValueError("客户端未提供 jwks 或 jwks_uri")
        cid_parsed = urllib.parse.urlparse(client_id_url)
        jwks_parsed = urllib.parse.urlparse(jwks_uri)
        if (jwks_parsed.scheme.lower(), jwks_parsed.netloc.lower()) != (cid_parsed.scheme.lower(), cid_parsed.netloc.lower()):
            raise ValueError("jwks_uri 必须与 client_id 同源")
        now = time.time()
        with self._lock:
            cached = self._jwks_cache.get(jwks_uri)
            if cached and cached[0] > now:
                return cached[1]
        proxy = self._get_fetch_proxy()
        status, _headers, body = safe_fetch(
            jwks_uri,
            headers={"Accept": "application/json"},
            timeout=10.0,
            max_bytes=64 * 1024,
            https_only=jwks_parsed.scheme.lower() == "https",
            allow_private=_is_localhost_url(jwks_uri),
            proxy=proxy,
        )
        if status != 200:
            raise ValueError(f"拉取客户端 JWKS 失败：HTTP {status}")
        jwks = json.loads(body.decode("utf-8"))
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            raise ValueError("客户端 JWKS 格式无效")
        with self._lock:
            self._jwks_cache[jwks_uri] = (now + 600.0, jwks)
        return jwks

    def _verify_private_key_jwt(self, client: dict[str, Any], assertion: str) -> None:
        if client["type"] != "cimd":
            raise ValueError("仅 CIMD 客户端支持 private_key_jwt")
        doc = self._get_cimd_doc_cached(client["client_id"])
        jwks = self._get_cimd_jwks(client["client_id"], doc)
        try:
            header = jwt.get_unverified_header(assertion)
        except Exception as exc:
            raise ValueError("client_assertion JWT 头部无效") from exc
        alg = str(header.get("alg") or "")
        allowed_algs = {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
        if alg not in allowed_algs:
            raise ValueError(f"不支持的 client_assertion 算法：{alg}")
        kid = header.get("kid")
        keys = jwks.get("keys", [])
        candidates = [k for k in keys if isinstance(k, dict) and (not kid or k.get("kid") == kid)]
        if not candidates:
            candidates = [k for k in keys if isinstance(k, dict)]
        issuer = self.issuer_url()
        allowed_auds = {f"{issuer}/oauth/token", issuer}
        last_err: Optional[Exception] = None
        verified_payload: Optional[dict[str, Any]] = None
        for jwk_dict in candidates:
            try:
                key_obj = jwt.PyJWK.from_dict(jwk_dict).key
                payload = jwt.decode(
                    assertion,
                    key=key_obj,
                    algorithms=[alg],
                    options={"verify_aud": False, "require": ["iss", "sub", "aud", "exp"]},
                )
                verified_payload = payload
                break
            except Exception as exc:
                last_err = exc
                continue
        if verified_payload is None:
            raise ValueError(f"client_assertion 验签失败：{last_err}")
        if verified_payload.get("iss") != client["client_id"] or verified_payload.get("sub") != client["client_id"]:
            raise ValueError("client_assertion iss/sub 与 client_id 不匹配")
        aud = verified_payload.get("aud")
        aud_list = aud if isinstance(aud, list) else [aud]
        if not any(str(a).rstrip("/") in allowed_auds for a in aud_list):
            raise ValueError("client_assertion aud 不匹配")
        jti = str(verified_payload.get("jti") or "").strip()
        if jti:
            now = time.time()
            with self._lock:
                if len(self._used_jti) > 5000:
                    stale = [k for k, exp_ts in self._used_jti.items() if exp_ts <= now]
                    for k in stale:
                        self._used_jti.pop(k, None)
                if jti in self._used_jti and self._used_jti[jti] > now:
                    raise ValueError("client_assertion jti 已被重放")
                self._used_jti[jti] = float(verified_payload.get("exp") or (now + 300))

    def authenticate_token_client(
        self,
        request: Request,
        form: dict[str, str],
    ) -> dict[str, Any]:
        """Authenticate OAuth client at /oauth/token or /oauth/revoke."""
        auth_header = request.headers.get("authorization", "").strip()
        basic_client_id = ""
        basic_secret = ""
        if auth_header.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
                raw_id, _, raw_sec = decoded.partition(":")
                basic_client_id = urllib.parse.unquote_plus(raw_id)
                basic_secret = urllib.parse.unquote_plus(raw_sec)
            except Exception:
                raise HTTPException(status_code=401, detail={"error": "invalid_client", "error_description": "Invalid Basic auth header"})

        assertion_type = form.get("client_assertion_type", "").strip()
        assertion = form.get("client_assertion", "").strip()
        form_client_id = form.get("client_id", "").strip()
        form_secret = form.get("client_secret", "")

        client_id = basic_client_id or form_client_id
        if not client_id and assertion:
            try:
                unverified = jwt.decode(assertion, options={"verify_signature": False})
                client_id = str(unverified.get("sub") or unverified.get("iss") or "").strip()
            except Exception:
                pass
        if not client_id:
            raise HTTPException(status_code=401, detail={"error": "invalid_client", "error_description": "Missing client_id"})

        client = self.find_allowed_client(client_id)
        if not client:
            raise HTTPException(status_code=401, detail={"error": "invalid_client", "error_description": "Unknown or disallowed client_id"})

        if assertion_type == "urn:ietf:params:oauth:client-assertion-type:jwt-bearer" and assertion:
            try:
                self._verify_private_key_jwt(client, assertion)
                return client
            except Exception as exc:
                raise HTTPException(status_code=401, detail={"error": "invalid_client", "error_description": str(exc)}) from exc

        expected_secret = str(client.get("client_secret") or "")
        if expected_secret:
            provided = basic_secret if basic_client_id else form_secret
            if not provided or not secrets.compare_digest(provided, expected_secret):
                raise HTTPException(status_code=401, detail={"error": "invalid_client", "error_description": "Invalid client_secret"})
            return client

        # Public client (auth_method = none): if CIMD declared private_key_jwt, require assertion
        if client["type"] == "cimd":
            try:
                doc = self._get_cimd_doc_cached(client["client_id"])
                if doc.get("auth_method") == "private_key_jwt":
                    raise HTTPException(
                        status_code=401,
                        detail={"error": "invalid_client", "error_description": "Client requires private_key_jwt"},
                    )
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=401, detail={"error": "invalid_client", "error_description": str(exc)}) from exc

        return client

    # ---- Authorize Validation & Interaction Creation ----

    def validate_authorize_request(self, params: dict[str, str]) -> dict[str, Any]:
        client_id = str(params.get("client_id") or "").strip()
        redirect_uri = str(params.get("redirect_uri") or "").strip()
        response_type = str(params.get("response_type") or "").strip()
        code_challenge = str(params.get("code_challenge") or "").strip()
        code_challenge_method = str(params.get("code_challenge_method") or "").strip()
        state = str(params.get("state") or "")
        raw_scope = str(params.get("scope") or "").strip()
        raw_resource = str(params.get("resource") or "").strip()

        client = self.find_allowed_client(client_id)
        if not client:
            raise ValueError(f"客户端 {client_id or '(空)'} 不在 EasyMail 允许的 OAuth 白名单内，请先在后台「设置 → MCP / OAuth」中添加。")

        client_name = client.get("name") or ""
        if client["type"] == "cimd":
            doc = self._get_cimd_doc_cached(client_id)
            if not client_name and doc.get("client_name"):
                client_name = str(doc["client_name"])
            if redirect_uri not in doc.get("redirect_uris", []):
                raise ValueError("回调地址未在客户端元数据文档（CIMD）中声明。")

        if not redirect_uri or redirect_uri not in client.get("redirect_uris", []):
            raise ValueError("回调地址不在 EasyMail 允许的白名单内。")

        if response_type != "code":
            raise _OAuthRedirectError(redirect_uri, state, self.issuer_url(), "unsupported_response_type", "Only response_type=code is supported")

        if not code_challenge or len(code_challenge) < 43 or len(code_challenge) > 128:
            raise _OAuthRedirectError(redirect_uri, state, self.issuer_url(), "invalid_request", "PKCE code_challenge is required")
        if code_challenge_method != "S256":
            raise _OAuthRedirectError(redirect_uri, state, self.issuer_url(), "invalid_request", "Only PKCE S256 is supported")

        expected_resource = self.resource_url()
        if raw_resource:
            if _canonical_url(raw_resource) != _canonical_url(expected_resource):
                raise _OAuthRedirectError(redirect_uri, state, self.issuer_url(), "invalid_target", "Unknown resource")
            bound_resource = expected_resource
        else:
            bound_resource = expected_resource

        # Parse scopes: ignore `openid`, allow `offline_access`, reject unknown scopes
        tokens = list(dict.fromkeys(s for s in raw_scope.split() if s))
        unknown = [s for s in tokens if s not in OAUTH_SCOPES and s not in {"offline_access", "openid"}]
        if unknown:
            raise _OAuthRedirectError(
                redirect_uri,
                state,
                self.issuer_url(),
                "invalid_scope",
                f"Unsupported scope: {' '.join(unknown)}",
            )
        requested_resource_scopes = [s for s in tokens if s in OAUTH_SCOPES]
        if not requested_resource_scopes:
            # Default to mail:read when client omitted resource scopes
            requested_resource_scopes = ["mail:read"]
        offline = ("offline_access" in tokens) or (not raw_scope)

        uid = secrets.token_urlsafe(24)
        interaction = {
            "uid": uid,
            "client_id": client_id,
            "client_name": client_name or client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "resource": bound_resource,
            "requested_scopes": requested_resource_scopes,
            "offline": offline,
        }
        self.storage.create_oauth_interaction(uid, interaction, time.time() + 600.0)
        return interaction

    def issue_authorization_code(
        self,
        *,
        interaction: dict[str, Any],
        granted_scopes: list[str],
        scope_mode: str,
        allowed_groups: list[str],
        allowed_accounts: list[str],
        include_locked: bool,
    ) -> tuple[str, dict[str, Any]]:
        grant_id = f"gr_{secrets.token_urlsafe(20)}"
        authz = self.storage.create_oauth_authorization(
            grant_id=grant_id,
            client_id=interaction["client_id"],
            client_name=interaction.get("client_name") or interaction["client_id"],
            resource=interaction["resource"],
            scopes=granted_scopes,
            scope_mode=scope_mode,
            allowed_groups=allowed_groups,
            allowed_accounts=allowed_accounts,
            include_locked=include_locked,
        )
        raw_code = f"emoc_{secrets.token_urlsafe(32)}"
        code_payload = {
            "grant_id": grant_id,
            "client_id": interaction["client_id"],
            "redirect_uri": interaction["redirect_uri"],
            "code_challenge": interaction["code_challenge"],
            "resource": interaction["resource"],
            "scopes": granted_scopes,
            "offline": bool(interaction.get("offline", True)),
        }
        self.storage.store_oauth_code(_sha256_hex(raw_code), grant_id, code_payload, time.time() + 300.0)
        return raw_code, authz

    def exchange_authorization_code(
        self,
        *,
        client: dict[str, Any],
        code: str,
        redirect_uri: str,
        code_verifier: str,
        resource: str = "",
    ) -> dict[str, Any]:
        if not code:
            raise _OAuthTokenError("invalid_request", "Missing code")
        status, payload = self.storage.consume_oauth_code(_sha256_hex(code))
        if status == "replayed":
            if payload and payload.get("grant_id"):
                self.storage.revoke_oauth_grant(str(payload["grant_id"]), reason="code_replay")
                self.storage.append_log(
                    "warn",
                    "mcp_oauth",
                    "replay",
                    client["client_id"],
                    "检测到 OAuth 授权码重放，已自动撤销整个授权",
                    {"grant_id": payload.get("grant_id")},
                )
            raise _OAuthTokenError("invalid_grant", "Authorization code already used")
        if status == "not_found":
            raise _OAuthTokenError("invalid_grant", "Invalid authorization code")
        if status == "expired" or not payload:
            raise _OAuthTokenError("invalid_grant", "Authorization code expired")

        if payload["client_id"] != client["client_id"]:
            raise _OAuthTokenError("invalid_grant", "Client mismatch")
        if payload["redirect_uri"] != redirect_uri:
            raise _OAuthTokenError("invalid_grant", "redirect_uri mismatch")
        if resource and _canonical_url(resource) != _canonical_url(payload["resource"]):
            raise _OAuthTokenError("invalid_target", "resource mismatch")

        if not code_verifier or len(code_verifier) < 43 or len(code_verifier) > 128:
            raise _OAuthTokenError("invalid_grant", "Invalid code_verifier")
        computed = _b64url_sha256(code_verifier)
        if not secrets.compare_digest(computed, str(payload["code_challenge"])):
            raise _OAuthTokenError("invalid_grant", "PKCE verification failed")

        authz = self.storage.find_oauth_authorization_by_grant(payload["grant_id"])
        if not authz or authz["revoked_at"]:
            raise _OAuthTokenError("invalid_grant", "Authorization has been revoked")

        return self._mint_token_pair(
            grant_id=payload["grant_id"],
            client_id=client["client_id"],
            resource=payload["resource"],
            scopes=list(payload["scopes"]),
            issue_refresh=bool(payload.get("offline", True)),
        )

    def exchange_refresh_token(
        self,
        *,
        client: dict[str, Any],
        refresh_token: str,
        requested_scope: str = "",
        resource: str = "",
    ) -> dict[str, Any]:
        if not refresh_token:
            raise _OAuthTokenError("invalid_request", "Missing refresh_token")
        status, record = self.storage.consume_refresh_token(_sha256_hex(refresh_token))
        if status == "replayed":
            if record and record.get("grant_id"):
                self.storage.revoke_oauth_grant(str(record["grant_id"]), reason="token_replay")
                self.storage.append_log(
                    "warn",
                    "mcp_oauth",
                    "replay",
                    client["client_id"],
                    "检测到 Refresh Token 重放，已立即撤销整个授权",
                    {"grant_id": record.get("grant_id")},
                )
            raise _OAuthTokenError("invalid_grant", "Refresh token replay detected; authorization revoked")
        if status == "not_found" or not record:
            raise _OAuthTokenError("invalid_grant", "Invalid refresh token")
        if status == "expired":
            raise _OAuthTokenError("invalid_grant", "Refresh token expired")
        if record["client_id"] != client["client_id"]:
            raise _OAuthTokenError("invalid_grant", "Client mismatch")
        if resource and _canonical_url(resource) != _canonical_url(record["resource"]):
            raise _OAuthTokenError("invalid_target", "resource mismatch")

        authz = self.storage.find_oauth_authorization_by_grant(record["grant_id"])
        if not authz or authz["revoked_at"]:
            raise _OAuthTokenError("invalid_grant", "Authorization revoked")

        granted_scopes = [s for s in record["scopes"] if s in authz["scopes"]]
        if requested_scope.strip():
            req_list = [s for s in requested_scope.split() if s and s not in {"offline_access", "openid"}]
            if any(s not in granted_scopes for s in req_list):
                raise _OAuthTokenError("invalid_scope", "Cannot escalate scope on refresh")
            final_scopes = req_list or granted_scopes
        else:
            final_scopes = granted_scopes

        return self._mint_token_pair(
            grant_id=record["grant_id"],
            client_id=client["client_id"],
            resource=record["resource"],
            scopes=final_scopes,
            issue_refresh=True,
        )

    def _mint_token_pair(
        self,
        *,
        grant_id: str,
        client_id: str,
        resource: str,
        scopes: list[str],
        issue_refresh: bool,
    ) -> dict[str, Any]:
        now = time.time()
        access_ttl = config.mcp_oauth_access_token_ttl
        refresh_ttl = config.mcp_oauth_refresh_token_ttl
        raw_access = f"emoa_{secrets.token_urlsafe(32)}"
        self.storage.store_oauth_token(
            token_hash=_sha256_hex(raw_access),
            token_kind="access",
            grant_id=grant_id,
            client_id=client_id,
            resource=resource,
            scopes=scopes,
            expires_at=now + access_ttl,
        )
        result: dict[str, Any] = {
            "access_token": raw_access,
            "token_type": "Bearer",
            "expires_in": access_ttl,
            "scope": " ".join(scopes),
        }
        if issue_refresh:
            raw_refresh = f"emor_{secrets.token_urlsafe(36)}"
            self.storage.store_oauth_token(
                token_hash=_sha256_hex(raw_refresh),
                token_kind="refresh",
                grant_id=grant_id,
                client_id=client_id,
                resource=resource,
                scopes=scopes,
                expires_at=now + refresh_ttl,
            )
            result["refresh_token"] = raw_refresh
        return result

    def revoke_token(self, client: dict[str, Any], raw_token: str) -> None:
        if not raw_token:
            return
        record = self.storage.find_oauth_token(_sha256_hex(raw_token))
        if not record:
            return
        if record["client_id"] != client["client_id"]:
            return
        self.storage.revoke_oauth_grant(record["grant_id"], reason="client_revoke")
        self.storage.append_log(
            "info",
            "mcp_oauth",
            "revoke",
            client["client_id"],
            "客户端主动撤销 OAuth 令牌",
            {"grant_id": record["grant_id"]},
        )

    # ---- Resource Server Verification (called on /mcp) ----

    def resolve_access_token(self, raw_token: str) -> Optional[dict[str, Any]]:
        if not self.is_enabled():
            return None
        if len(raw_token) < 20 or len(raw_token) > 512:
            return None
        record = self.storage.find_oauth_token(_sha256_hex(raw_token), token_kind="access")
        if not record or record["consumed"]:
            return None
        if record["expires_at"] <= time.time():
            return None
        if _canonical_url(record["resource"]) != _canonical_url(self.resource_url()):
            return None
        if not self.find_allowed_client(record["client_id"]):
            return None
        authz = self.storage.find_oauth_authorization_by_grant(record["grant_id"])
        if not authz or authz["revoked_at"]:
            return None
        if authz["client_id"] != record["client_id"]:
            return None
        if _canonical_url(authz["resource"]) != _canonical_url(self.resource_url()):
            return None

        # Intersect token scopes with grant scopes so neither side can escalate
        effective_scopes = [s for s in record["scopes"] if s in authz["scopes"] and s in OAUTH_SCOPES]
        try:
            self.storage.touch_oauth_authorization(authz["id"])
        except Exception:
            pass
        return {
            "authorization_id": authz["id"],
            "grant_id": authz["grant_id"],
            "client_id": authz["client_id"],
            "client_name": authz["client_name"],
            "scopes": effective_scopes,
            "scope_mode": authz["scope_mode"],
            "allowed_groups": authz["allowed_groups"],
            "allowed_accounts": authz["allowed_accounts"],
            "include_locked": bool(authz["include_locked"]),
        }


class _OAuthRedirectError(Exception):
    def __init__(self, redirect_uri: str, state: str, issuer: str, error: str, description: str) -> None:
        super().__init__(description)
        self.redirect_uri = redirect_uri
        self.state = state
        self.issuer = issuer
        self.error = error
        self.description = description

    def build_redirect_url(self) -> str:
        return build_callback_url(
            self.redirect_uri,
            {
                "error": self.error,
                "error_description": self.description,
                **({"state": self.state} if self.state else {}),
                **({"iss": self.issuer} if self.issuer else {}),
            },
        )


class _OAuthTokenError(Exception):
    def __init__(self, error: str, description: str, status_code: int = 400) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status_code = status_code


def build_callback_url(redirect_uri: str, extra_params: dict[str, str]) -> str:
    parsed = urllib.parse.urlparse(redirect_uri)
    existing = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    existing.extend((k, v) for k, v in extra_params.items() if v is not None)
    next_query = urllib.parse.urlencode(existing)
    return urllib.parse.urlunparse(parsed._replace(query=next_query))


# ---- Zero-JS Server-Rendered HTML Pages (Login / Consent / Error) ----

def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _client_host(client_id: str) -> Optional[str]:
    parsed = urllib.parse.urlparse(client_id)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return parsed.netloc
    return None


def _page_layout(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{_esc(title)} · EasyMail</title>
<style>
:root{{--bg:#f4f6f9;--card:#fff;--text:#18181b;--muted:#64748b;--line:#e2e8f0;--soft:#f8fafc;--primary:#0284c7;--primary-soft:#e0f2fe;--danger:#dc2626;--ok-bg:#ecfdf5;--ok-text:#047857;--blue-bg:#eff6ff;--blue-text:#1d4ed8;--red-bg:#fef2f2;--red-text:#b91c1c}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f172a;--card:#1e293b;--text:#f1f5f9;--muted:#94a3b8;--line:#334155;--soft:#0f172a;--primary:#38bdf8;--primary-soft:#0c4a6e;--danger:#f87171;--ok-bg:#064e3b;--ok-text:#6ee7b7;--blue-bg:#1e3a8a;--blue-text:#93c5fd;--red-bg:#450a0a;--red-text:#fca5a5}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
main{{max-width:660px;margin:36px auto;padding:0 16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px 24px 0;box-shadow:0 8px 30px rgba(15,23,42,.06)}}
.card>:last-child{{margin-bottom:24px}}
h1{{font-size:20px;margin:0 0 14px}}
p{{margin:0 0 12px}}
.muted{{color:var(--muted)}}
.small{{font-size:12px}}
.mono{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;word-break:break-all}}
label{{display:block}}
input[type=text],input[type=email],input[type=password]{{width:100%;padding:9px 11px;border:1px solid var(--line);border-radius:8px;background:transparent;color:inherit;font:inherit;margin:4px 0 12px}}
input[type=checkbox],input[type=radio]{{accent-color:var(--primary);width:16px;height:16px;flex:none}}
.app{{display:flex;gap:12px;align-items:center;margin-bottom:16px}}
.app-icon{{width:44px;height:44px;border-radius:11px;background:var(--primary-soft);color:var(--primary);display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:700;flex:none}}
.app-name{{font-size:16px;font-weight:600}}
.who{{display:flex;justify-content:space-between;align-items:center;gap:12px;background:var(--soft);border-radius:10px;padding:9px 12px;margin:0 0 18px}}
.section{{margin:0 0 20px}}
.section-title{{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-weight:600;margin-bottom:8px}}
.section-title .muted{{font-weight:400;font-size:12px}}
.options{{border:1px solid var(--line);border-radius:10px;overflow:hidden}}
.opt{{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;cursor:pointer}}
.opt+.opt{{border-top:1px solid var(--line)}}
.opt input{{margin-top:3px}}
.opt-body{{flex:1;min-width:0}}
.opt-head{{display:flex;align-items:center;gap:8px;flex-wrap:wrap}}
.opt-desc{{display:block;color:var(--muted);font-size:12.5px;margin-top:2px}}
.tag{{font-size:11.5px;line-height:18px;padding:0 6px;border-radius:4px;white-space:nowrap}}
.tag-read{{background:var(--ok-bg);color:var(--ok-text)}}
.tag-write{{background:var(--blue-bg);color:var(--blue-text)}}
.code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;color:var(--muted)}}
.seg{{display:inline-flex;gap:2px;padding:2px;background:var(--soft);border:1px solid var(--line);border-radius:8px}}
.seg label{{display:flex;align-items:center;gap:5px;padding:4px 10px;border-radius:6px;font-size:12.5px;font-weight:400;color:var(--muted);cursor:pointer;white-space:nowrap}}
.scope-note{{background:var(--soft);border-radius:8px;padding:10px 12px;color:var(--muted);font-size:13px}}
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;max-height:280px;overflow:auto;padding:2px}}
.item-box{{display:flex;gap:9px;align-items:center;min-width:0;border:1px solid var(--line);border-radius:8px;padding:8px 10px;cursor:pointer}}
.item-text{{flex:1;min-width:0}}
.item-main{{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500;font-size:13px}}
.item-sub{{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--muted);font-size:11.5px}}
.lock-check{{display:flex;gap:8px;align-items:center;margin-top:10px;font-size:12.5px;color:var(--muted);cursor:pointer}}
@supports selector(:has(*)){{
.seg label{{position:relative}}
.seg input{{position:absolute;opacity:0;pointer-events:none}}
.seg label:has(input:checked){{background:var(--card);color:var(--text);font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,.12)}}
.picker-groups,.picker-accounts{{display:none}}
.scope-section:has(input[name=scope_mode][value=groups]:checked) .picker-groups{{display:block}}
.scope-section:has(input[name=scope_mode][value=groups]:checked) .note-all{{display:none}}
.scope-section:has(input[name=scope_mode][value=accounts]:checked) .picker-accounts{{display:block}}
.scope-section:has(input[name=scope_mode][value=accounts]:checked) .note-all{{display:none}}
.item-box:has(input:checked){{border-color:var(--primary);background:var(--primary-soft)}}
}}
.error{{color:var(--danger);background:var(--red-bg);border-radius:8px;padding:9px 12px;margin-bottom:14px;font-size:13px}}
.actions{{display:flex;gap:10px;justify-content:flex-end;align-items:center;position:sticky;bottom:0;background:var(--card);border-top:1px solid var(--line);margin:0 -24px;padding:14px 24px;border-radius:0 0 14px 14px}}
.actions .muted{{margin-right:auto;font-size:12px}}
.actions button.primary{{order:2}}
button{{font:inherit;padding:8px 18px;border-radius:8px;border:1px solid var(--line);background:transparent;color:inherit;cursor:pointer}}
button.primary{{background:var(--primary);border-color:var(--primary);color:#fff;font-weight:500}}
button.link{{border:none;padding:0;color:var(--primary);background:none;font-size:13px}}
details{{margin:0 0 16px}}
summary{{cursor:pointer}}
@media (max-width:560px){{.grid{{grid-template-columns:1fr}}}}
</style>
</head>
<body><main><div class="card">{body}</div></main></body>
</html>"""


def render_error_page(title: str, message: str) -> str:
    return _page_layout(
        title,
        f"<h1>{_esc(title)}</h1>"
        f"<p>{_esc(message)}</p>"
        f'<p class="muted small">可以关闭此页面，回到发起授权的应用（如 Meta Muse / ChatGPT / Claude）重新连接。</p>',
    )


def _render_client_header(client_id: str, client_name: str) -> str:
    display_name = client_name or "外部 AI 助手"
    initial = display_name[0].upper() if display_name else "M"
    host = _client_host(client_id)
    from_text = f" · 来自 {_esc(host)}" if host else ""
    return (
        f'<div class="app">'
        f'<div class="app-icon" aria-hidden="true">{_esc(initial)}</div>'
        f'<div><div class="app-name">{_esc(display_name)}</div>'
        f'<div class="muted small">请求通过 MCP 访问你的 EasyMail{from_text}</div></div>'
        f"</div>"
    )


def render_login_page(
    *,
    uid: str,
    csrf_token: str,
    client_id: str,
    client_name: str,
    error: str = "",
    email_prefill: str = "",
) -> str:
    err_html = f'<div class="error">{_esc(error)}</div>' if error else ""
    body = (
        f"<h1>登录 EasyMail</h1>"
        f"{_render_client_header(client_id, client_name)}"
        f"{err_html}"
        f'<form method="post" action="{OAUTH_INTERACTION_PATH}/{_esc(uid)}/login">'
        f'<input type="hidden" name="csrf" value="{_esc(csrf_token)}">'
        f'<label>管理员账号<input type="email" name="email" autocomplete="username" required value="{_esc(email_prefill)}"></label>'
        f'<label>密码<input type="password" name="password" autocomplete="current-password" required></label>'
        f'<p class="muted small">登录后仍需你确认权限和可访问邮箱范围，登录本身不会直接授予任何访问权限。</p>'
        f'<div class="actions">'
        f'<button type="submit" class="primary">登录</button>'
        f'<button type="submit" formaction="{OAUTH_INTERACTION_PATH}/{_esc(uid)}/abort" formnovalidate>取消</button>'
        f"</div></form>"
    )
    return _page_layout("登录 EasyMail", body)


def render_consent_page(
    *,
    uid: str,
    csrf_token: str,
    client_id: str,
    client_name: str,
    admin_email: str,
    requested_scopes: list[str],
    groups: list[dict[str, Any]],
    accounts: list[dict[str, Any]],
    error: str = "",
    keep_scopes: Optional[list[str]] = None,
    keep_mode: str = "all",
    keep_groups: Optional[list[str]] = None,
    keep_accounts: Optional[list[str]] = None,
    keep_include_locked: bool = False,
) -> str:
    err_html = f'<div class="error">{_esc(error)}</div>' if error else ""
    selected_scopes = set(keep_scopes if keep_scopes is not None else requested_scopes)
    scope_rows: list[str] = []
    for scope_name in RESOURCE_SCOPES:
        if scope_name not in requested_scopes:
            continue
        meta = OAUTH_SCOPES[scope_name]
        checked = " checked" if scope_name in selected_scopes else ""
        scope_rows.append(
            f'<label class="opt">'
            f'<input type="checkbox" name="scope" value="{_esc(scope_name)}"{checked}>'
            f'<span class="opt-body">'
            f'<span class="opt-head"><b>{_esc(meta["label"])}</b>'
            f'<span class="tag {meta["tag_class"]}">{_esc(meta["tag_text"])}</span>'
            f'<span class="code">{_esc(scope_name)}</span></span>'
            f'<span class="opt-desc">{_esc(meta["description"])}</span>'
            f"</span></label>"
        )

    picked_groups = set(keep_groups or [])
    group_boxes: list[str] = []
    for grp in groups:
        gname = str(grp["name"])
        gcount = int(grp["count"])
        glocked = bool(grp.get("locked", False))
        checked = " checked" if gname in picked_groups else ""
        lock_badge = " 🔒已锁定" if glocked else ""
        group_boxes.append(
            f'<label class="item-box">'
            f'<input type="checkbox" name="group" value="{_esc(gname)}"{checked}>'
            f'<span class="item-text"><span class="item-main">{_esc(gname)}{lock_badge}</span>'
            f'<span class="item-sub">{gcount} 个邮箱</span></span></label>'
        )

    picked_accounts = set(keep_accounts or [])
    account_boxes: list[str] = []
    for acc in accounts:
        aemail = str(acc["email"])
        agroup = str(acc.get("group_name") or "未分组")
        alocked = bool(acc.get("locked", False))
        checked = " checked" if aemail in picked_accounts else ""
        sub_text = f"{agroup}{' 🔒' if alocked else ''}"
        account_boxes.append(
            f'<label class="item-box" title="{_esc(aemail)}">'
            f'<input type="checkbox" name="account" value="{_esc(aemail)}"{checked}>'
            f'<span class="item-text"><span class="item-main">{_esc(aemail)}</span>'
            f'<span class="item-sub">{_esc(sub_text)}</span></span></label>'
        )

    mode_all_checked = " checked" if keep_mode == "all" else ""
    mode_groups_checked = " checked" if keep_mode == "groups" else ""
    mode_accounts_checked = " checked" if keep_mode == "accounts" else ""
    lock_checked = " checked" if keep_include_locked else ""

    body = (
        f"<h1>授权确认</h1>"
        f"{_render_client_header(client_id, client_name)}"
        f'<form method="post" action="{OAUTH_INTERACTION_PATH}/{_esc(uid)}/switch" class="who">'
        f'<input type="hidden" name="csrf" value="{_esc(csrf_token)}">'
        f'<span>以 <b>{_esc(admin_email)}</b> 的身份授权</span>'
        f'<button type="submit" class="link">切换账号</button></form>'
        f"{err_html}"
        f'<form method="post" action="{OAUTH_INTERACTION_PATH}/{_esc(uid)}/confirm">'
        f'<input type="hidden" name="csrf" value="{_esc(csrf_token)}">'
        f'<div class="section">'
        f'<div class="section-title"><span>请求的权限</span><span class="muted">可取消勾选不想授予的权限（不包含删信与发信）</span></div>'
        f'<div class="options">{"".join(scope_rows)}</div>'
        f"</div>"
        f'<div class="section scope-section">'
        f'<div class="section-title"><span>可访问邮箱范围</span>'
        f'<span class="seg">'
        f'<label><input type="radio" name="scope_mode" value="all"{mode_all_checked}>全部邮箱</label>'
        f'<label><input type="radio" name="scope_mode" value="groups"{mode_groups_checked}>按分组</label>'
        f'<label><input type="radio" name="scope_mode" value="accounts"{mode_accounts_checked}>按邮箱</label>'
        f"</span></div>"
        f'<div class="scope-note note-all">允许访问全部 {len(accounts)} 个邮箱中的非锁定分组账号（含后续新增账号）。</div>'
        f'<div class="picker-groups"><div class="grid">{"".join(group_boxes) or "<div class=scope-note>暂无分组</div>"}</div></div>'
        f'<div class="picker-accounts"><div class="grid">{"".join(account_boxes) or "<div class=scope-note>暂无邮箱</div>"}</div></div>'
        f'<label class="lock-check"><input type="checkbox" name="include_locked" value="1"{lock_checked}>允许访问已锁定分组中的邮箱（默认关闭，保护核心账号）</label>'
        f"</div>"
        f'<details class="small muted"><summary>应用详情</summary><div class="mono">client_id: {_esc(client_id)}</div></details>'
        f'<div class="actions">'
        f'<span class="muted">可随时在「设置 → MCP / OAuth」一键撤销</span>'
        f'<button type="submit" class="primary">允许授权</button>'
        f'<button type="submit" formaction="{OAUTH_INTERACTION_PATH}/{_esc(uid)}/abort" formnovalidate>拒绝</button>'
        f"</div></form>"
    )
    return _page_layout("授权确认", body)
