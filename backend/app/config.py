from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _hash_password(password: str, salt: str | None = None) -> str:
    salt_value = salt or secrets.token_urlsafe(24)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_value.encode("utf-8"),
        260000,
    )
    return f"pbkdf2_sha256$260000${salt_value}${base64.b64encode(digest).decode('ascii')}"


def _verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, iterations_text, salt, encoded = password_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            int(iterations_text),
        )
        return secrets.compare_digest(base64.b64encode(digest).decode("ascii"), encoded)
    except Exception:
        return False


def _random_admin_email() -> str:
    return f"admin-{secrets.token_hex(4)}@easymail.local"


def _random_password() -> str:
    return secrets.token_urlsafe(24)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, *, min_val: int, max_val: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(min_val, min(max_val, int(raw)))
    except ValueError:
        return default


def _load_or_create_runtime_config(data_dir: Path) -> tuple[dict[str, Any], dict[str, str] | None]:
    data_dir.mkdir(parents=True, exist_ok=True)
    config_path = data_dir / "runtime_config.json"
    if config_path.exists():
        try:
            payload = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                if "session_epoch" not in payload:
                    payload["session_epoch"] = 1
                    _write_runtime_config(data_dir, payload)
                try:
                    os.chmod(config_path, 0o600)
                except OSError:
                    pass
                return payload, None
        except Exception:
            pass

    generated_password = os.getenv("ADMIN_PASSWORD") or _random_password()
    generated_admin_email = os.getenv("ADMIN_EMAIL") or _random_admin_email()
    payload = {
        "admin_email": generated_admin_email,
        "admin_password_hash": _hash_password(generated_password),
        "jwt_secret": os.getenv("JWT_SECRET") or secrets.token_urlsafe(48),
        "token_expire_hours": int(os.getenv("TOKEN_EXPIRE_HOURS", "168") or "168"),
        "session_epoch": 1,
    }
    _write_runtime_config(data_dir, payload)
    return payload, {"admin_email": generated_admin_email, "admin_password": generated_password}


def _write_runtime_config(data_dir: Path, payload: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    config_path = data_dir / "runtime_config.json"
    tmp_path = config_path.with_suffix(".json.tmp")
    fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    tmp_path.replace(config_path)
    try:
        os.chmod(config_path, 0o600)
    except OSError:
        pass


@dataclass
class AppConfig:
    app_name: str
    app_subtitle: str
    app_description: str
    app_version: str
    admin_email: str
    admin_password_hash: str
    jwt_secret: str
    token_expire_hours: int
    session_epoch: int
    data_dir: Path
    cors_origins_raw: str
    trust_proxy: bool = False
    trusted_proxy_hops: int = 1
    public_url: str = ""
    cookie_secure_mode: str = "auto"
    receive_workers: int = 3
    login_workers: int = 2
    body_workers: int = 3
    mcp_oauth_access_token_ttl: int = 900
    mcp_oauth_refresh_token_ttl: int = 2592000
    mcp_oauth_rate_limit_per_min: int = 60
    generated_credentials: dict[str, str] | None = None

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins_raw.split(",") if item.strip()]

    @property
    def public_settings(self) -> dict:
        return {
            "site_name": self.app_name,
            "site_subtitle": self.app_subtitle,
            "site_description": self.app_description,
            "version": self.app_version,
        }

    def verify_admin_password(self, password: str) -> bool:
        return _verify_password(password, self.admin_password_hash)


def _build_config() -> AppConfig:
    data_dir = Path(os.getenv("DATA_DIR", "/app/data"))
    runtime_config, generated_credentials = _load_or_create_runtime_config(data_dir)
    cookie_secure_raw = os.getenv("COOKIE_SECURE", "auto").strip().lower()
    if cookie_secure_raw not in {"auto", "true", "false"}:
        cookie_secure_raw = "auto"
    return AppConfig(
        app_name=os.getenv("APP_NAME", "EasyMail"),
        app_subtitle=os.getenv("APP_SUBTITLE", "Compose 驱动的多邮箱 IMAP 管理平台"),
        app_description=os.getenv("APP_DESCRIPTION", "面向多邮箱账号的统一收件、管理与日志排查平台。"),
        app_version=os.getenv("APP_VERSION", "0.2.1"),
        admin_email=str(runtime_config.get("admin_email") or "admin@easymail.local"),
        admin_password_hash=str(runtime_config.get("admin_password_hash") or ""),
        jwt_secret=str(runtime_config.get("jwt_secret") or secrets.token_urlsafe(48)),
        token_expire_hours=int(runtime_config.get("token_expire_hours", 168) or 168),
        session_epoch=max(1, int(runtime_config.get("session_epoch", 1) or 1)),
        data_dir=data_dir,
        cors_origins_raw=os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"),
        trust_proxy=_env_bool("TRUST_PROXY", False),
        trusted_proxy_hops=_env_int("TRUSTED_PROXY_HOPS", 1, min_val=1, max_val=5),
        public_url=os.getenv("PUBLIC_URL", "").strip().rstrip("/"),
        cookie_secure_mode=cookie_secure_raw,
        receive_workers=_env_int("RECEIVE_WORKERS", 3, min_val=1, max_val=8),
        login_workers=_env_int("LOGIN_WORKERS", 2, min_val=1, max_val=6),
        body_workers=_env_int("BODY_WORKERS", 3, min_val=1, max_val=8),
        mcp_oauth_access_token_ttl=_env_int("MCP_OAUTH_ACCESS_TOKEN_TTL_SEC", 900, min_val=60, max_val=86400),
        mcp_oauth_refresh_token_ttl=_env_int(
            "MCP_OAUTH_REFRESH_TOKEN_TTL_SEC",
            2592000,
            min_val=3600,
            max_val=365 * 86400,
        ),
        mcp_oauth_rate_limit_per_min=_env_int("MCP_OAUTH_RATE_LIMIT_PER_MIN", 60, min_val=5, max_val=600),
        generated_credentials=generated_credentials,
    )


config = _build_config()


def rotate_session_epoch() -> int:
    """Increment session_epoch to immediately revoke all previously issued admin sessions."""
    runtime_config, _ = _load_or_create_runtime_config(config.data_dir)
    next_epoch = max(1, int(runtime_config.get("session_epoch", config.session_epoch) or config.session_epoch)) + 1
    runtime_config["session_epoch"] = next_epoch
    _write_runtime_config(config.data_dir, runtime_config)
    config.session_epoch = next_epoch
    return next_epoch


def update_admin_credentials(admin_email: str, admin_password: str) -> None:
    runtime_config, _ = _load_or_create_runtime_config(config.data_dir)
    runtime_config["admin_email"] = admin_email
    runtime_config["admin_password_hash"] = _hash_password(admin_password)
    # Rotate both JWT secret and session_epoch on credential update
    runtime_config["jwt_secret"] = secrets.token_urlsafe(48)
    next_epoch = max(1, int(runtime_config.get("session_epoch", config.session_epoch) or config.session_epoch)) + 1
    runtime_config["session_epoch"] = next_epoch
    runtime_config["token_expire_hours"] = int(
        runtime_config.get("token_expire_hours", config.token_expire_hours) or config.token_expire_hours
    )
    _write_runtime_config(config.data_dir, runtime_config)

    config.admin_email = admin_email
    config.admin_password_hash = str(runtime_config["admin_password_hash"])
    config.jwt_secret = str(runtime_config["jwt_secret"])
    config.session_epoch = next_epoch
    config.token_expire_hours = int(runtime_config["token_expire_hours"])
