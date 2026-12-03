from __future__ import annotations

import base64
import binascii
import hashlib
import os
import secrets
from pathlib import Path
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ENC_PREFIX = "enc:v1:"

# Fixed HKDF info labels — never rename once released
INFO_SECRETS = b"easymail:secrets:v1"
INFO_BACKUP = b"easymail:backup:v1"
INFO_OAUTH_ED25519 = b"easymail:oauth:ed25519:v1"


class CryptoError(ValueError):
    """Raised when ciphertext decryption or key validation fails."""


def chmod_private(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, 0o600)
    except OSError:
        pass


def mask_secret(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "********"
    if len(text) <= 12:
        return f"{text[:2]}****{text[-2:]}"
    return f"{text[:4]}****{text[-4:]}"


def is_encrypted_value(value: object) -> bool:
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def _decode_master_key(raw: str) -> bytes:
    cleaned = raw.strip()
    if not cleaned:
        raise CryptoError("EASYMAIL_MASTER_KEY 不能为空")
    if len(cleaned) == 64:
        try:
            key = bytes.fromhex(cleaned)
            if len(key) == 32:
                return key
        except ValueError:
            pass
    try:
        padded = cleaned + "=" * (-len(cleaned) % 4)
        key = base64.b64decode(padded, validate=False)
        if len(key) == 32:
            return key
    except (ValueError, binascii.Error):
        pass
    try:
        padded = cleaned + "=" * (-len(cleaned) % 4)
        key = base64.urlsafe_b64decode(padded)
        if len(key) == 32:
            return key
    except (ValueError, binascii.Error):
        pass
    raise CryptoError("EASYMAIL_MASTER_KEY 必须是 32 字节（64 位 hex 或 32 字节 base64）")


def _derive_subkey(master_key: bytes, info: bytes, length: int = 32) -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=length,
        salt=None,
        info=info,
    )
    return hkdf.derive(master_key)


class CryptoBox:
    """HKDF + AES-256-GCM credential encryption helper with AAD binding."""

    def __init__(self, data_dir: Path, master_key_override: Optional[bytes] = None) -> None:
        self.data_dir = data_dir
        self.master_key_source = "override"
        if master_key_override is not None:
            if len(master_key_override) != 32:
                raise CryptoError("master_key 必须为 32 字节")
            self._master_key = master_key_override
        else:
            self._master_key = self._load_or_create_master_key(data_dir)
        self._secrets_key = _derive_subkey(self._master_key, INFO_SECRETS)
        self._backup_key = _derive_subkey(self._master_key, INFO_BACKUP)
        self._secrets_gcm = AESGCM(self._secrets_key)
        self._backup_gcm = AESGCM(self._backup_key)

    def _load_or_create_master_key(self, data_dir: Path) -> bytes:
        env_raw = os.getenv("EASYMAIL_MASTER_KEY", "").strip()
        if env_raw:
            self.master_key_source = "env"
            return _decode_master_key(env_raw)

        data_dir.mkdir(parents=True, exist_ok=True)
        key_file = data_dir / "master.key"
        if key_file.exists():
            self.master_key_source = "file"
            chmod_private(key_file)
            return _decode_master_key(key_file.read_text(encoding="utf-8"))

        key = secrets.token_bytes(32)
        tmp_path = key_file.with_suffix(".key.tmp")
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(key.hex() + "\n")
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        chmod_private(tmp_path)
        tmp_path.replace(key_file)
        chmod_private(key_file)
        self.master_key_source = "generated"
        print(
            f"[EasyMail][security] 未设置 EASYMAIL_MASTER_KEY，已自动生成主密钥并保存至 {key_file}（0600）。"
            "请务必妥善备份，或将内容迁移至环境变量 EASYMAIL_MASTER_KEY，丢失后已加密凭据将无法解密。",
            flush=True,
        )
        return key

    @property
    def master_key_fingerprint(self) -> str:
        return hashlib.sha256(self._master_key).hexdigest()[:12]

    def encrypt_secret(self, plaintext: str, *, aad: str = "") -> str:
        if plaintext is None:
            return ""
        text = str(plaintext)
        if not text:
            return ""
        iv = os.urandom(12)
        aad_bytes = aad.encode("utf-8") if aad else None
        ct = self._secrets_gcm.encrypt(iv, text.encode("utf-8"), aad_bytes)
        encoded = base64.urlsafe_b64encode(iv + ct).decode("ascii")
        return f"{ENC_PREFIX}{encoded}"

    def decrypt_secret(self, value: str, *, aad: str = "") -> str:
        if value is None:
            return ""
        text = str(value)
        if not text:
            return ""
        if not text.startswith(ENC_PREFIX):
            # Seamless backward compatibility with historical plaintext rows/backups
            return text
        encoded = text[len(ENC_PREFIX) :]
        try:
            raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        except Exception as exc:
            raise CryptoError("密文编码损坏，无法解码") from exc
        if len(raw) < 28:  # 12B IV + 16B GCM tag minimum
            raise CryptoError("密文长度无效")
        iv = raw[:12]
        ct = raw[12:]
        aad_bytes = aad.encode("utf-8") if aad else None
        try:
            plain_bytes = self._secrets_gcm.decrypt(iv, ct, aad_bytes)
        except InvalidTag as exc:
            raise CryptoError("密文认证失败（主密钥不匹配或数据已被篡改）") from exc
        return plain_bytes.decode("utf-8")

    def derive_oauth_ed25519_public_jwk(self) -> dict[str, str]:
        seed = _derive_subkey(self._master_key, INFO_OAUTH_ED25519, 32)
        priv = Ed25519PrivateKey.from_private_bytes(seed)
        pub_bytes = priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        x = base64.urlsafe_b64encode(pub_bytes).rstrip(b"=").decode("ascii")
        return {
            "kty": "OKP",
            "crv": "Ed25519",
            "x": x,
            "alg": "EdDSA",
            "use": "sig",
            "kid": "easymail-ed25519-1",
        }
