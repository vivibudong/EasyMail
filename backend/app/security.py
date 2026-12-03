from __future__ import annotations

import threading
import time

from fastapi import HTTPException, Request, UploadFile

from .config import config

LOGIN_RATE_LIMIT_WINDOW_SECONDS = 600
LOGIN_RATE_LIMIT_MAX_IP_ATTEMPTS = 10
LOGIN_RATE_LIMIT_MAX_ACCOUNT_ATTEMPTS = 30
MAX_IMPORT_UPLOAD_BYTES = 10 * 1024 * 1024   # 10 MB
MAX_BACKUP_UPLOAD_BYTES = 20 * 1024 * 1024   # 20 MB


def get_client_ip(request: Request) -> str:
    """
    Extract client IP safely:
    - When TRUST_PROXY is False (default): always use direct socket peer (request.client.host),
      completely ignoring client-spoofable X-Forwarded-For / X-Real-IP headers.
    - When TRUST_PROXY is True: prefer proxy-overwritten X-Real-IP; otherwise pick the
      rightmost trusted hop from X-Forwarded-For (never the spoofable leftmost value).
    """
    direct = request.client.host if request.client else "unknown"
    if not config.trust_proxy:
        return direct
    real_ip = request.headers.get("X-Real-IP", "").strip()
    if real_ip:
        return real_ip
    forwarded_raw = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded_raw:
        hops = [part.strip() for part in forwarded_raw.split(",") if part.strip()]
        if hops:
            idx = max(0, len(hops) - max(1, int(config.trusted_proxy_hops)))
            return hops[idx]
    return direct


class LoginRateLimiter:
    """Atomic dual-dimension brute-force limiter (per-IP + per-account/global)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ip_attempts: dict[str, list[float]] = {}
        self._account_attempts: dict[str, list[float]] = {}

    def _prune(self, store: dict[str, list[float]], cutoff: float, cap: int = 2000) -> None:
        if len(store) <= cap:
            return
        stale = [k for k, vals in store.items() if not any(ts > cutoff for ts in vals)]
        for k in stale:
            store.pop(k, None)
        if len(store) > cap:
            # Drop oldest entries if still over cap
            ordered = sorted(store.items(), key=lambda kv: kv[1][-1] if kv[1] else 0.0)
            for k, _ in ordered[: len(store) - cap]:
                store.pop(k, None)

    def check(self, ip: str, account_key: str = "") -> None:
        now = time.time()
        cutoff = now - LOGIN_RATE_LIMIT_WINDOW_SECONDS
        norm_acc = account_key.strip().lower() or "__admin__"
        with self._lock:
            ip_list = [ts for ts in self._ip_attempts.get(ip, []) if ts > cutoff]
            if ip_list:
                self._ip_attempts[ip] = ip_list
            else:
                self._ip_attempts.pop(ip, None)
            if len(ip_list) >= LOGIN_RATE_LIMIT_MAX_IP_ATTEMPTS:
                wait_seconds = max(1, int(LOGIN_RATE_LIMIT_WINDOW_SECONDS - (now - ip_list[0])))
                raise HTTPException(
                    status_code=429,
                    detail=f"登录失败次数过多，请 {wait_seconds} 秒后再试",
                )

            acc_list = [ts for ts in self._account_attempts.get(norm_acc, []) if ts > cutoff]
            if acc_list:
                self._account_attempts[norm_acc] = acc_list
            else:
                self._account_attempts.pop(norm_acc, None)
            if len(acc_list) >= LOGIN_RATE_LIMIT_MAX_ACCOUNT_ATTEMPTS:
                wait_seconds = max(1, int(LOGIN_RATE_LIMIT_WINDOW_SECONDS - (now - acc_list[0])))
                raise HTTPException(
                    status_code=429,
                    detail=f"该账号登录失败次数过多，请 {wait_seconds} 秒后再试",
                )

    def record_failure(self, ip: str, account_key: str = "") -> None:
        now = time.time()
        cutoff = now - LOGIN_RATE_LIMIT_WINDOW_SECONDS
        norm_acc = account_key.strip().lower() or "__admin__"
        with self._lock:
            ip_list = [ts for ts in self._ip_attempts.get(ip, []) if ts > cutoff]
            ip_list.append(now)
            self._ip_attempts[ip] = ip_list
            self._prune(self._ip_attempts, cutoff)

            acc_list = [ts for ts in self._account_attempts.get(norm_acc, []) if ts > cutoff]
            acc_list.append(now)
            self._account_attempts[norm_acc] = acc_list
            self._prune(self._account_attempts, cutoff, cap=500)

    def clear(self, ip: str, account_key: str = "") -> None:
        norm_acc = account_key.strip().lower() or "__admin__"
        with self._lock:
            self._ip_attempts.pop(ip, None)
            self._account_attempts.pop(norm_acc, None)

    def reset_all(self) -> None:
        with self._lock:
            self._ip_attempts.clear()
            self._account_attempts.clear()


login_rate_limiter = LoginRateLimiter()


async def read_upload_limited(file: UploadFile, max_bytes: int, label: str = "上传文件") -> bytes:
    """Stream-read an UploadFile enforcing a strict byte limit, returning HTTP 413 if exceeded."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 256 * 1024
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            limit_mb = max(1, max_bytes // (1024 * 1024))
            raise HTTPException(
                status_code=413,
                detail=f"{label}体积超过 {limit_mb} MB 上限",
            )
        chunks.append(chunk)
    return b"".join(chunks)
