from __future__ import annotations

import base64
import io
import json
import sqlite3
import stat
import zipfile
from pathlib import Path

import pytest

from app.crypto import CryptoBox, ENC_PREFIX, mask_secret
from app.manager import MailManager
from app.models import AppSettings, MailAccount, account_to_dict, settings_to_dict
from app.storage import SqliteStorage


def test_crypto_roundtrip_aad_and_tamper(tmp_path: Path):
    box = CryptoBox(tmp_path)
    key_path = tmp_path / "master.key"
    assert key_path.exists()
    mode = stat.S_IMODE(key_path.stat().st_mode)
    assert mode == 0o600

    plaintext = "super-secret-refresh-token-12345"
    ct = box.encrypt_secret(plaintext, aad="account:a@example.com:token")
    assert ct.startswith(ENC_PREFIX)
    assert plaintext not in ct

    # Correct AAD decrypts cleanly
    assert box.decrypt_secret(ct, aad="account:a@example.com:token") == plaintext

    # Cross-account AAD substitution MUST fail
    with pytest.raises(Exception):
        box.decrypt_secret(ct, aad="account:b@example.com:token")

    # Tampered ciphertext MUST fail
    encoded_part = ct[len(ENC_PREFIX) :]
    padded = encoded_part + "=" * ((4 - len(encoded_part) % 4) % 4)
    raw = bytearray(base64.urlsafe_b64decode(padded))
    raw[-1] ^= 0x01
    tampered = ENC_PREFIX + base64.urlsafe_b64encode(bytes(raw)).rstrip(b"=").decode("ascii")
    with pytest.raises(Exception):
        box.decrypt_secret(tampered, aad="account:a@example.com:token")

    # Legacy plaintext passes through transparently
    assert box.decrypt_secret("legacy-plain-value", aad="account:a@example.com:token") == "legacy-plain-value"
    assert box.encrypt_secret("", aad="x") == ""
    assert box.decrypt_secret("", aad="x") == ""


def test_crypto_jwk_and_mask_secret(tmp_path: Path):
    box1 = CryptoBox(tmp_path)
    box2 = CryptoBox(tmp_path)
    jwk1 = box1.derive_oauth_ed25519_public_jwk()
    jwk2 = box2.derive_oauth_ed25519_public_jwk()
    assert jwk1 == jwk2
    assert jwk1["kty"] == "OKP"
    assert jwk1["crv"] == "Ed25519"
    assert "d" not in jwk1  # Public key only!

    assert mask_secret("") == ""
    assert mask_secret("short") == "********"
    masked = mask_secret("123456789:ABCDEFGHijklmnop")
    assert masked.startswith("1234")
    assert masked.endswith("mnop")
    assert "ABCDEFGH" not in masked


def test_storage_encrypts_at_rest_and_migrates_legacy_plaintext(tmp_path: Path):
    # Step 1: Create a legacy plaintext database simulating v0.1.7 schema
    db_path = tmp_path / "easymail.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE accounts (
            email TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    legacy_acc = account_to_dict(
        MailAccount(
            email="legacy@outlook.com",
            password="PlainPass123",
            auth_code_or_client_id="client-xyz",
            token="M.C107_PLAIN_REFRESH",
            imap_host="outlook.office365.com",
            imap_port=993,
            status="登录成功",
        )
    )
    conn.execute(
        "INSERT INTO accounts (email, payload, updated_at) VALUES (?, ?, ?)",
        ("legacy@outlook.com", json.dumps(legacy_acc, ensure_ascii=False), "2026-12-01T00:00:00"),
    )
    legacy_settings = settings_to_dict(
        AppSettings(
            telegram_bot_token="987654:LEGACY_BOT_SECRET",
            translate_api_key="sk-legacy-translate-key",
        )
    )
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES ('app_settings', ?, ?)",
        (json.dumps(legacy_settings, ensure_ascii=False), "2026-12-01T00:00:00"),
    )
    conn.commit()
    conn.close()

    # Step 2: Open with new SqliteStorage -> triggers automatic plaintext migration
    storage = SqliteStorage(tmp_path)

    # Verify raw SQLite rows are now ciphertext (enc:v1:), NOT plaintext
    raw_conn = sqlite3.connect(db_path)
    acc_raw_str = raw_conn.execute(
        "SELECT payload FROM accounts WHERE email = ?", ("legacy@outlook.com",)
    ).fetchone()[0]
    assert "PlainPass123" not in acc_raw_str
    assert "M.C107_PLAIN_REFRESH" not in acc_raw_str
    acc_raw = json.loads(acc_raw_str)
    assert acc_raw["password"].startswith(ENC_PREFIX)
    assert acc_raw["token"].startswith(ENC_PREFIX)

    settings_raw = raw_conn.execute("SELECT value FROM settings WHERE key = 'app_settings'").fetchone()[0]
    assert "LEGACY_BOT_SECRET" not in settings_raw
    assert "sk-legacy-translate-key" not in settings_raw
    parsed_settings_raw = json.loads(settings_raw)
    assert parsed_settings_raw["telegram_bot_token"].startswith(ENC_PREFIX)
    assert parsed_settings_raw["translate_api_key"].startswith(ENC_PREFIX)
    raw_conn.close()

    # Verify transparent decryption via SqliteStorage API
    accounts = storage.load_accounts()
    assert len(accounts) == 1
    assert accounts[0].email == "legacy@outlook.com"
    assert accounts[0].password == "PlainPass123"
    assert accounts[0].token == "M.C107_PLAIN_REFRESH"

    loaded_settings = storage.load_settings()
    assert loaded_settings.telegram_bot_token == "987654:LEGACY_BOT_SECRET"
    assert loaded_settings.translate_api_key == "sk-legacy-translate-key"


def test_encrypted_backup_and_restore_roundtrip(tmp_path: Path):
    storage = SqliteStorage(tmp_path)
    manager = MailManager(storage)
    # Prevent background worker from touching live network during restore test
    manager.enqueue_login = lambda account, priority=50: None  # type: ignore[method-assign]

    acc = MailAccount(
        email="alice@outlook.com",
        password="AliceSecretPassword",
        auth_code_or_client_id="cid-alice",
        token="M.C107_ALICE_TOKEN",
        imap_host="outlook.office365.com",
        imap_port=993,
        status="登录成功",
    )
    with manager.lock:
        manager.accounts = [acc]
        storage.save_accounts(manager.accounts)
        manager.settings.telegram_bot_token = "111222:TG_BACKUP_SECRET"
        manager.settings.backup_include_plaintext = False
        manager.settings.backup_directory = str(tmp_path / "backups")
        storage.save_settings(manager.settings)

    backup_info = manager.backup_accounts_now(trigger_source="test")
    backup_path = Path(backup_info["path"])
    assert backup_path.exists()
    assert stat.S_IMODE(backup_path.stat().st_mode) == 0o600
    zip_bytes = backup_path.read_bytes()

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        # Plaintext export must NOT be included when backup_include_plaintext=False
        assert "accounts-plain.txt" not in names
        assert "accounts.json" in names
        assert "settings.json" in names
        accounts_blob = zf.read("accounts.json").decode("utf-8")
        settings_blob = zf.read("settings.json").decode("utf-8")
        assert "AliceSecretPassword" not in accounts_blob
        assert "M.C107_ALICE_TOKEN" not in accounts_blob
        assert "TG_BACKUP_SECRET" not in settings_blob
        assert ENC_PREFIX in accounts_blob
        assert ENC_PREFIX in settings_blob

    # Wipe DB and restore from encrypted backup using the same master key
    with manager.lock:
        manager.accounts = []
        storage.save_accounts([])
        manager.settings.telegram_bot_token = ""
        storage.save_settings(manager.settings)

    result = manager.restore_backup(zip_bytes)
    assert result["accounts"] == 1
    assert manager.accounts[0].password == "AliceSecretPassword"
    assert manager.accounts[0].token == "M.C107_ALICE_TOKEN"
    assert manager.settings.telegram_bot_token == "111222:TG_BACKUP_SECRET"

    # Also test restoring a legacy plaintext backup ZIP (v0.1.7 compatibility)
    legacy_buf = io.BytesIO()
    with zipfile.ZipFile(legacy_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "accounts.json",
            json.dumps(
                [
                    account_to_dict(
                        MailAccount(
                            email="legacy-zip@outlook.com",
                            password="LegacyZipPassword",
                            auth_code_or_client_id="cid",
                            token="M.C107_LEGACY_ZIP",
                            imap_host="outlook.office365.com",
                            imap_port=993,
                            status="待登录",
                        )
                    )
                ]
            ),
        )
        zf.writestr(
            "settings.json",
            json.dumps(settings_to_dict(AppSettings(telegram_bot_token="333444:OLD_ZIP_TG"))),
        )

    result2 = manager.restore_backup(legacy_buf.getvalue())
    assert result2["accounts"] == 1
    assert manager.accounts[0].email == "legacy-zip@outlook.com"
    assert manager.accounts[0].password == "LegacyZipPassword"
    assert manager.settings.telegram_bot_token == "333444:OLD_ZIP_TG"
