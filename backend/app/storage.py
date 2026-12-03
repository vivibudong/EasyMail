from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from .crypto import CryptoBox, chmod_private, is_encrypted_value
from .models import (
    AppSettings,
    MailAccount,
    MailItem,
    account_from_dict,
    account_to_dict,
    mail_item_from_dict,
    mail_item_to_dict,
    settings_from_dict,
    settings_to_dict,
)
from .proxy_support import ProxyConfig

ACCOUNT_SECRET_FIELDS = (
    "password",
    "auth_code_or_client_id",
    "token",
    "cached_access_token",
    "cached_graph_access_token",
)

SETTINGS_SECRET_FIELDS = (
    "telegram_bot_token",
    "translate_api_key",
)


class SqliteStorage:
    MAX_APP_LOGS = 5000
    MAX_REFRESH_HISTORY = 200
    MAX_NOTIFIED_MAILS = 50000

    def __init__(self, base_dir: Path, *, crypto_box: Optional[CryptoBox] = None) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.base_dir / "easymail.db"
        self.crypto = crypto_box or CryptoBox(self.base_dir)
        self._log_write_count = 0
        self._initialize()
        migrated = self.migrate_plaintext_secrets()
        if migrated["accounts"] or migrated["settings"]:
            self.append_log(
                "info",
                "security",
                "crypto_migrate",
                "sqlite",
                "已自动将历史明文凭据升级为 AES-256-GCM 静态加密",
                {**migrated, "key_source": self.crypto.master_key_source},
            )
        self._tighten_db_permissions()

    @staticmethod
    def _utc_now_iso() -> str:
        return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()

    def _tighten_db_permissions(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            chmod_private(Path(f"{self.db_path}{suffix}"))

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000;")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode = WAL;
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS accounts (
                    email TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS read_state (
                    local_key TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mail_cache (
                    local_key TEXT PRIMARY KEY,
                    account_email TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    date_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_mail_cache_account_email
                ON mail_cache(account_email);

                CREATE INDEX IF NOT EXISTS idx_mail_cache_date_value
                ON mail_cache(date_value DESC);

                CREATE TABLE IF NOT EXISTS graph_delta_state (
                    account_email TEXT NOT NULL,
                    folder_id TEXT NOT NULL,
                    delta_link TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (account_email, folder_id)
                );

                CREATE TABLE IF NOT EXISTS refresh_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    trigger_source TEXT NOT NULL,
                    payload TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS task_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    level TEXT NOT NULL,
                    category TEXT NOT NULL,
                    action TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    message TEXT NOT NULL,
                    detail TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_app_logs_created_at
                ON app_logs(created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_app_logs_category
                ON app_logs(category);

                CREATE TABLE IF NOT EXISTS api_tokens (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    scopes TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL DEFAULT '',
                    last_used_ip TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_api_tokens_hash
                ON api_tokens(token_hash);

                CREATE TABLE IF NOT EXISTS notified_mails (
                    dedup_key TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS proxies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    password_enc TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mcp_oauth_interactions (
                    uid TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    consumed INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_mcp_oauth_interactions_exp
                ON mcp_oauth_interactions(expires_at);

                CREATE TABLE IF NOT EXISTS mcp_oauth_authorizations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    grant_id TEXT NOT NULL UNIQUE,
                    client_id TEXT NOT NULL,
                    client_name TEXT NOT NULL DEFAULT '',
                    resource TEXT NOT NULL,
                    scopes TEXT NOT NULL,
                    scope_mode TEXT NOT NULL DEFAULT 'all',
                    allowed_groups TEXT NOT NULL DEFAULT '[]',
                    allowed_accounts TEXT NOT NULL DEFAULT '[]',
                    include_locked INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT NOT NULL DEFAULT '',
                    revoked_at TEXT NOT NULL DEFAULT '',
                    revoke_reason TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_mcp_oauth_authz_grant
                ON mcp_oauth_authorizations(grant_id);

                CREATE TABLE IF NOT EXISTS mcp_oauth_codes (
                    code_hash TEXT PRIMARY KEY,
                    grant_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    consumed INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_mcp_oauth_codes_grant
                ON mcp_oauth_codes(grant_id);

                CREATE TABLE IF NOT EXISTS mcp_oauth_tokens (
                    token_hash TEXT PRIMARY KEY,
                    token_kind TEXT NOT NULL,
                    grant_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    resource TEXT NOT NULL,
                    scopes TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    consumed INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_mcp_oauth_tokens_grant
                ON mcp_oauth_tokens(grant_id);

                CREATE INDEX IF NOT EXISTS idx_mcp_oauth_tokens_exp
                ON mcp_oauth_tokens(expires_at);
                """
            )
            self._prune_old_records(connection)
            self._ensure_incremental_vacuum(connection)

    # ---- Encryption / Decryption Helpers ----

    def _encrypt_account_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        out = dict(data)
        email_key = str(out.get("email", "") or "").strip().lower()
        for field in ACCOUNT_SECRET_FIELDS:
            val = str(out.get(field, "") or "")
            if val:
                out[field] = self.crypto.encrypt_secret(val, aad=f"account:{email_key}:{field}")
            else:
                out[field] = ""
        return out

    def decrypt_account_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        out = dict(data)
        email_key = str(out.get("email", "") or "").strip().lower()
        for field in ACCOUNT_SECRET_FIELDS:
            val = str(out.get(field, "") or "")
            if val:
                out[field] = self.crypto.decrypt_secret(val, aad=f"account:{email_key}:{field}")
        return out

    def _encrypt_settings_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        out = dict(data)
        for field in SETTINGS_SECRET_FIELDS:
            val = str(out.get(field, "") or "")
            if val:
                out[field] = self.crypto.encrypt_secret(val, aad=f"setting:{field}")
            else:
                out[field] = ""
        return out

    def decrypt_settings_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        out = dict(data)
        for field in SETTINGS_SECRET_FIELDS:
            val = str(out.get(field, "") or "")
            if val:
                out[field] = self.crypto.decrypt_secret(val, aad=f"setting:{field}")
        return out

    def encrypt_account_for_backup(self, account: MailAccount) -> dict[str, Any]:
        return self._encrypt_account_dict(account_to_dict(account))

    def encrypt_settings_for_backup(self, settings: AppSettings) -> dict[str, Any]:
        return self._encrypt_settings_dict(settings_to_dict(settings))

    def migrate_plaintext_secrets(self) -> dict[str, int]:
        """Upgrade any legacy plaintext credentials in SQLite to AES-256-GCM enc:v1: on startup."""
        now = self._utc_now_iso()
        migrated_accounts = 0
        migrated_settings = 0
        with self._connect() as connection:
            rows = connection.execute("SELECT email, payload FROM accounts").fetchall()
            for row in rows:
                try:
                    raw_payload = json.loads(str(row["payload"]))
                except Exception:
                    continue
                if not isinstance(raw_payload, dict):
                    continue
                needs_migration = any(
                    bool(str(raw_payload.get(field, "") or ""))
                    and not is_encrypted_value(raw_payload.get(field))
                    for field in ACCOUNT_SECRET_FIELDS
                )
                if not needs_migration:
                    continue
                decrypted = self.decrypt_account_dict(raw_payload)
                encrypted = self._encrypt_account_dict(decrypted)
                connection.execute(
                    "UPDATE accounts SET payload = ?, updated_at = ? WHERE email = ?",
                    (json.dumps(encrypted, ensure_ascii=False), now, str(row["email"])),
                )
                migrated_accounts += 1

            setting_row = connection.execute(
                "SELECT value FROM settings WHERE key = ?",
                ("app_settings",),
            ).fetchone()
            if setting_row is not None:
                try:
                    raw_settings = json.loads(str(setting_row["value"]))
                except Exception:
                    raw_settings = None
                if isinstance(raw_settings, dict):
                    needs_setting_mig = any(
                        bool(str(raw_settings.get(field, "") or ""))
                        and not is_encrypted_value(raw_settings.get(field))
                        for field in SETTINGS_SECRET_FIELDS
                    )
                    if needs_setting_mig:
                        decrypted_s = self.decrypt_settings_dict(raw_settings)
                        encrypted_s = self._encrypt_settings_dict(decrypted_s)
                        connection.execute(
                            "UPDATE settings SET value = ?, updated_at = ? WHERE key = ?",
                            (json.dumps(encrypted_s, ensure_ascii=False), now, "app_settings"),
                        )
                        migrated_settings = 1
        return {"accounts": migrated_accounts, "settings": migrated_settings}

    # ---- Pruning & Maintenance ----

    def _prune_old_records(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            DELETE FROM app_logs
            WHERE id <= (
                SELECT id FROM app_logs ORDER BY id DESC LIMIT 1 OFFSET ?
            )
            """,
            (self.MAX_APP_LOGS,),
        )
        connection.execute(
            """
            DELETE FROM refresh_history
            WHERE id <= (
                SELECT id FROM refresh_history ORDER BY id DESC LIMIT 1 OFFSET ?
            )
            """,
            (self.MAX_REFRESH_HISTORY,),
        )
        now_ts = time.time()
        connection.execute("DELETE FROM mcp_oauth_interactions WHERE expires_at < ?", (now_ts - 3600,))
        connection.execute("DELETE FROM mcp_oauth_codes WHERE expires_at < ?", (now_ts - 3600,))
        connection.execute("DELETE FROM mcp_oauth_tokens WHERE expires_at < ?", (now_ts - 86400,))

    def _ensure_incremental_vacuum(self, connection: sqlite3.Connection) -> None:
        try:
            auto_vacuum_mode = int(connection.execute("PRAGMA auto_vacuum").fetchone()[0])
            freelist_count = int(connection.execute("PRAGMA freelist_count").fetchone()[0])
            if auto_vacuum_mode != 2:
                connection.commit()
                connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
                connection.execute("VACUUM")
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            elif freelist_count > 2000:
                connection.execute("PRAGMA incremental_vacuum(2000)")
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass

    # ---- Accounts (with Incremental UPSERT + Encryption) ----

    def load_accounts(self) -> list[MailAccount]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM accounts ORDER BY rowid ASC"
            ).fetchall()
        accounts: list[MailAccount] = []
        for row in rows:
            try:
                raw_payload = json.loads(str(row["payload"]))
                payload = self.decrypt_account_dict(raw_payload)
            except Exception:
                continue
            account = account_from_dict(payload)
            if account:
                accounts.append(account)
        return accounts

    def upsert_account(self, account: MailAccount) -> None:
        now = self._utc_now_iso()
        encrypted = self._encrypt_account_dict(account_to_dict(account))
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO accounts(email, payload, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (account.email, json.dumps(encrypted, ensure_ascii=False), now),
            )

    def upsert_accounts(self, accounts: list[MailAccount]) -> None:
        if not accounts:
            return
        now = self._utc_now_iso()
        rows = [
            (
                account.email,
                json.dumps(self._encrypt_account_dict(account_to_dict(account)), ensure_ascii=False),
                now,
            )
            for account in accounts
        ]
        with self._connect() as connection:
            connection.executemany(
                """
                INSERT INTO accounts(email, payload, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                rows,
            )

    def delete_accounts_by_emails(self, emails: set[str] | list[str]) -> None:
        cleaned = [str(e).strip() for e in emails if str(e).strip()]
        if not cleaned:
            return
        with self._connect() as connection:
            connection.executemany(
                "DELETE FROM accounts WHERE email = ?",
                [(item,) for item in cleaned],
            )
            connection.executemany(
                "DELETE FROM graph_delta_state WHERE account_email = ?",
                [(item,) for item in cleaned],
            )

    def rename_account(self, old_email: str, account: MailAccount) -> None:
        now = self._utc_now_iso()
        encrypted = self._encrypt_account_dict(account_to_dict(account))
        with self._connect() as connection:
            if old_email != account.email:
                connection.execute("DELETE FROM accounts WHERE email = ?", (old_email,))
                connection.execute("DELETE FROM graph_delta_state WHERE account_email = ?", (old_email,))
            connection.execute(
                """
                INSERT INTO accounts(email, payload, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    payload = excluded.payload,
                    updated_at = excluded.updated_at
                """,
                (account.email, json.dumps(encrypted, ensure_ascii=False), now),
            )

    def save_accounts(self, accounts: list[MailAccount]) -> None:
        """Full replace — reserved for backup restore or bulk rebuild."""
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute("DELETE FROM accounts")
            connection.executemany(
                "INSERT INTO accounts(email, payload, updated_at) VALUES(?, ?, ?)",
                [
                    (
                        account.email,
                        json.dumps(self._encrypt_account_dict(account_to_dict(account)), ensure_ascii=False),
                        now,
                    )
                    for account in accounts
                ],
            )

    # ---- Settings (Encrypted) ----

    def load_settings(self) -> AppSettings:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = ?",
                ("app_settings",),
            ).fetchone()
        if row is None:
            return AppSettings()
        try:
            raw_payload = json.loads(str(row["value"]))
            if not isinstance(raw_payload, dict):
                return AppSettings()
            payload = self.decrypt_settings_dict(raw_payload)
        except Exception:
            return AppSettings()
        return settings_from_dict(payload)

    def save_settings(self, settings: AppSettings) -> None:
        now = self._utc_now_iso()
        encrypted = self._encrypt_settings_dict(settings_to_dict(settings))
        payload = json.dumps(encrypted, ensure_ascii=False)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO settings(key, value, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                ("app_settings", payload, now),
            )

    def load_json_setting(self, key: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(str(row["value"]))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def save_json_setting(self, key: str, value: dict[str, Any]) -> None:
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO settings(key, value, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), now),
            )

    # ---- Read State (Incremental) ----

    def load_read_state(self) -> set[str]:
        with self._connect() as connection:
            rows = connection.execute("SELECT local_key FROM read_state").fetchall()
        return {str(row["local_key"]) for row in rows}

    def add_read_keys(self, keys: set[str] | list[str]) -> None:
        cleaned = [str(item).strip() for item in keys if str(item).strip()]
        if not cleaned:
            return
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO read_state(local_key, updated_at) VALUES(?, ?)",
                [(item, now) for item in cleaned],
            )

    def remove_read_keys(self, keys: set[str] | list[str]) -> None:
        cleaned = [str(item).strip() for item in keys if str(item).strip()]
        if not cleaned:
            return
        with self._connect() as connection:
            connection.executemany(
                "DELETE FROM read_state WHERE local_key = ?",
                [(item,) for item in cleaned],
            )

    def save_read_state(self, read_keys: set[str]) -> None:
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute("DELETE FROM read_state")
            connection.executemany(
                "INSERT INTO read_state(local_key, updated_at) VALUES(?, ?)",
                [(item, now) for item in sorted(read_keys)],
            )

    # ---- Mail Cache (Incremental UPSERT) ----

    def load_mail_cache(self, account: MailAccount, read_keys: set[str]) -> list[MailItem]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT payload
                FROM mail_cache
                WHERE account_email = ?
                ORDER BY date_value DESC, rowid DESC
                """,
                (account.email,),
            ).fetchall()
        mails: list[MailItem] = []
        for row in rows:
            try:
                payload = json.loads(str(row["payload"]))
            except Exception:
                continue
            item = mail_item_from_dict(payload)
            if not item:
                continue
            if item.local_key in read_keys:
                item.is_unread = False
            mails.append(item)
        return mails

    def save_mail_cache(
        self,
        account: MailAccount,
        *,
        delta_links: Optional[dict[str, str]] = None,
    ) -> None:
        now = self._utc_now_iso()
        desired_keys = {item.local_key for item in account.mails}
        with self._connect() as connection:
            existing_rows = connection.execute(
                "SELECT local_key FROM mail_cache WHERE account_email = ?",
                (account.email,),
            ).fetchall()
            stale_keys = [str(row["local_key"]) for row in existing_rows if str(row["local_key"]) not in desired_keys]
            if stale_keys:
                connection.executemany(
                    "DELETE FROM mail_cache WHERE local_key = ?",
                    [(key,) for key in stale_keys],
                )
            if account.mails:
                connection.executemany(
                    """
                    INSERT INTO mail_cache(local_key, account_email, payload, date_value, updated_at)
                    VALUES(?, ?, ?, ?, ?)
                    ON CONFLICT(local_key) DO UPDATE SET
                        account_email = excluded.account_email,
                        payload = excluded.payload,
                        date_value = excluded.date_value,
                        updated_at = excluded.updated_at
                    """,
                    [
                        (
                            item.local_key,
                            account.email,
                            json.dumps(mail_item_to_dict(item), ensure_ascii=False),
                            item.date_value.isoformat(),
                            now,
                        )
                        for item in account.mails
                    ],
                )
            if delta_links:
                for folder_id, delta_link in delta_links.items():
                    fid = str(folder_id or "").strip()
                    link = str(delta_link or "").strip()
                    if not fid:
                        continue
                    if not link:
                        connection.execute(
                            "DELETE FROM graph_delta_state WHERE account_email = ? AND folder_id = ?",
                            (account.email, fid),
                        )
                    else:
                        connection.execute(
                            """
                            INSERT INTO graph_delta_state(account_email, folder_id, delta_link, updated_at)
                            VALUES(?, ?, ?, ?)
                            ON CONFLICT(account_email, folder_id) DO UPDATE SET
                                delta_link = excluded.delta_link,
                                updated_at = excluded.updated_at
                            """,
                            (account.email, fid, link, now),
                        )

    def upsert_mail_item(self, account_email: str, item: MailItem) -> None:
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO mail_cache(local_key, account_email, payload, date_value, updated_at)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(local_key) DO UPDATE SET
                    account_email = excluded.account_email,
                    payload = excluded.payload,
                    date_value = excluded.date_value,
                    updated_at = excluded.updated_at
                """,
                (
                    item.local_key,
                    account_email,
                    json.dumps(mail_item_to_dict(item), ensure_ascii=False),
                    item.date_value.isoformat(),
                    now,
                ),
            )

    def remove_mail_cache(self, email_addr: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM mail_cache WHERE account_email = ?",
                (email_addr,),
            )
            connection.execute(
                "DELETE FROM graph_delta_state WHERE account_email = ?",
                (email_addr,),
            )

    def delete_mail_items(self, local_keys: list[str]) -> None:
        keys = [str(key).strip() for key in local_keys if str(key).strip()]
        if not keys:
            return
        with self._connect() as connection:
            connection.executemany(
                "DELETE FROM mail_cache WHERE local_key = ?",
                [(key,) for key in keys],
            )

    def clear_mail_cache(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM mail_cache")
            connection.execute("DELETE FROM graph_delta_state")

    # ---- Graph Delta Sync State ----

    def load_graph_delta_links(self, email_addr: str) -> dict[str, str]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT folder_id, delta_link FROM graph_delta_state WHERE account_email = ?",
                (email_addr,),
            ).fetchall()
        return {str(row["folder_id"]): str(row["delta_link"]) for row in rows if row["delta_link"]}

    def save_graph_delta_links(self, email_addr: str, links: dict[str, str]) -> None:
        if not links:
            return
        now = self._utc_now_iso()
        with self._connect() as connection:
            for folder_id, delta_link in links.items():
                fid = str(folder_id or "").strip()
                link = str(delta_link or "").strip()
                if not fid:
                    continue
                if not link:
                    connection.execute(
                        "DELETE FROM graph_delta_state WHERE account_email = ? AND folder_id = ?",
                        (email_addr, fid),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO graph_delta_state(account_email, folder_id, delta_link, updated_at)
                        VALUES(?, ?, ?, ?)
                        ON CONFLICT(account_email, folder_id) DO UPDATE SET
                            delta_link = excluded.delta_link,
                            updated_at = excluded.updated_at
                        """,
                        (email_addr, fid, link, now),
                    )

    def clear_graph_delta_links(self, email_addr: Optional[str] = None) -> None:
        with self._connect() as connection:
            if email_addr:
                connection.execute(
                    "DELETE FROM graph_delta_state WHERE account_email = ?",
                    (email_addr,),
                )
            else:
                connection.execute("DELETE FROM graph_delta_state")

    def clear_read_state(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM read_state")

    # ---- Refresh History / Task State / Logs ----

    def append_refresh_history(self, trigger_source: str, payload: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO refresh_history(created_at, trigger_source, payload) VALUES(?, ?, ?)",
                (
                    self._utc_now_iso(),
                    trigger_source,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            connection.execute(
                """
                DELETE FROM refresh_history
                WHERE id <= (
                    SELECT id FROM refresh_history ORDER BY id DESC LIMIT 1 OFFSET ?
                )
                """,
                (self.MAX_REFRESH_HISTORY,),
            )

    def load_refresh_history(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, created_at, trigger_source, payload
                FROM refresh_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        records: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(str(row["payload"]))
            except Exception:
                payload = {}
            records.append(
                {
                    "id": int(row["id"]),
                    "created_at": str(row["created_at"]),
                    "trigger_source": str(row["trigger_source"]),
                    "payload": payload,
                }
            )
        return records

    def save_task_state(self, key: str, value: dict[str, Any]) -> None:
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO task_state(key, value, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, ensure_ascii=False), now),
            )

    def load_task_state(self, key: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM task_state WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return {}
        try:
            payload = json.loads(str(row["value"]))
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    def append_log(
        self,
        level: str,
        category: str,
        action: str,
        subject: str,
        message: str,
        detail: dict[str, Any] | str | None = None,
    ) -> None:
        normalized_level = "warn" if str(level or "").strip().lower() == "warning" else str(level or "info").strip().lower()
        detail_payload: str
        if isinstance(detail, str):
            detail_payload = detail
        else:
            detail_payload = json.dumps(detail or {}, ensure_ascii=False)
        self._log_write_count += 1
        should_prune = self._log_write_count % 100 == 0
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO app_logs(created_at, level, category, action, subject, message, detail)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self._utc_now_iso(),
                    normalized_level,
                    category,
                    action,
                    subject,
                    message,
                    detail_payload,
                ),
            )
            if should_prune:
                connection.execute(
                    """
                    DELETE FROM app_logs
                    WHERE id <= (
                        SELECT id FROM app_logs ORDER BY id DESC LIMIT 1 OFFSET ?
                    )
                    """,
                    (self.MAX_APP_LOGS,),
                )
                connection.execute("PRAGMA incremental_vacuum(200)")

    def list_logs(
        self,
        *,
        category: str = "",
        level: str = "",
        keyword: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        where_clauses: list[str] = []
        values: list[Any] = []
        if category:
            where_clauses.append("category = ?")
            values.append(category)
        if level:
            norm_level = "warn" if level.lower() == "warning" else level.lower()
            if norm_level == "warn":
                where_clauses.append("level IN ('warn', 'warning')")
            else:
                where_clauses.append("level = ?")
                values.append(norm_level)
        if keyword:
            where_clauses.append("(subject LIKE ? OR message LIKE ? OR detail LIKE ?)")
            pattern = f"%{keyword}%"
            values.extend([pattern, pattern, pattern])
        sql = """
            SELECT id, created_at, level, category, action, subject, message, detail
            FROM app_logs
        """
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        sql += " ORDER BY id DESC LIMIT ?"
        values.append(limit)

        with self._connect() as connection:
            rows = connection.execute(sql, values).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            detail_value = str(row["detail"])
            parsed_detail: Any
            try:
                parsed_detail = json.loads(detail_value)
            except Exception:
                parsed_detail = detail_value
            lvl = str(row["level"])
            if lvl == "warning":
                lvl = "warn"
            items.append(
                {
                    "id": int(row["id"]),
                    "created_at": str(row["created_at"]),
                    "level": lvl,
                    "category": str(row["category"]),
                    "action": str(row["action"]),
                    "subject": str(row["subject"]),
                    "message": str(row["message"]),
                    "detail": parsed_detail,
                }
            )
        return items

    # ---- API Tokens ----

    def create_api_token(self, token_id: str, name: str, token_hash: str, scopes: list[str]) -> dict[str, Any]:
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO api_tokens(id, name, token_hash, scopes, enabled, created_at, last_used_at, last_used_ip)
                VALUES(?, ?, ?, ?, 1, ?, '', '')
                """,
                (token_id, name, token_hash, json.dumps(scopes, ensure_ascii=False), now),
            )
        return {
            "id": token_id,
            "name": name,
            "scopes": scopes,
            "enabled": True,
            "created_at": now,
            "last_used_at": "",
            "last_used_ip": "",
        }

    def find_api_token_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, name, scopes, enabled, created_at, last_used_at, last_used_ip
                FROM api_tokens
                WHERE token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
        if row is None:
            return None
        try:
            scopes = json.loads(str(row["scopes"]))
        except Exception:
            scopes = []
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "scopes": [str(item) for item in scopes if str(item).strip()],
            "enabled": bool(row["enabled"]),
            "created_at": str(row["created_at"]),
            "last_used_at": str(row["last_used_at"]),
            "last_used_ip": str(row["last_used_ip"]),
        }

    def touch_api_token(self, token_id: str, ip_address: str = "") -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE api_tokens
                SET last_used_at = ?, last_used_ip = ?
                WHERE id = ?
                """,
                (self._utc_now_iso(), ip_address, token_id),
            )

    def list_api_tokens(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, name, scopes, enabled, created_at, last_used_at, last_used_ip
                FROM api_tokens
                ORDER BY created_at DESC
                """
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            try:
                scopes = json.loads(str(row["scopes"]))
            except Exception:
                scopes = []
            items.append(
                {
                    "id": str(row["id"]),
                    "name": str(row["name"]),
                    "scopes": [str(item) for item in scopes if str(item).strip()],
                    "enabled": bool(row["enabled"]),
                    "created_at": str(row["created_at"]),
                    "last_used_at": str(row["last_used_at"]),
                    "last_used_ip": str(row["last_used_ip"]),
                }
            )
        return items

    def set_api_token_enabled(self, token_id: str, enabled: bool) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE api_tokens SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, token_id),
            )
        return cursor.rowcount > 0

    def delete_api_token(self, token_id: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM api_tokens WHERE id = ?",
                (token_id,),
            )
        return cursor.rowcount > 0

    # ---- Notified Keys ----

    def load_notified_keys(self) -> set[str]:
        with self._connect() as connection:
            rows = connection.execute("SELECT dedup_key FROM notified_mails").fetchall()
        return {str(row["dedup_key"]) for row in rows}

    def add_notified_keys(self, keys: set[str] | list[str]) -> None:
        cleaned = [str(item).strip() for item in keys if str(item).strip()]
        if not cleaned:
            return
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO notified_mails(dedup_key, created_at) VALUES(?, ?)",
                [(item, now) for item in cleaned],
            )
            count = int(connection.execute("SELECT COUNT(*) FROM notified_mails").fetchone()[0])
            if count > self.MAX_NOTIFIED_MAILS + 5000:
                connection.execute(
                    """
                    DELETE FROM notified_mails
                    WHERE rowid <= (
                        SELECT rowid FROM notified_mails ORDER BY rowid DESC LIMIT 1 OFFSET ?
                    )
                    """,
                    (self.MAX_NOTIFIED_MAILS,),
                )

    # ---- Proxies (Encrypted Password) ----

    def _row_to_proxy(self, row: sqlite3.Row) -> ProxyConfig:
        pid = int(row["id"])
        enc_pass = str(row["password_enc"] or "")
        password = self.crypto.decrypt_secret(enc_pass, aad=f"proxy:{pid}:password") if enc_pass else ""
        return ProxyConfig(
            id=pid,
            name=str(row["name"]),
            protocol=str(row["protocol"]),
            host=str(row["host"]),
            port=int(row["port"]),
            username=str(row["username"] or ""),
            password=password,
            created_at=str(row["created_at"] or ""),
            updated_at=str(row["updated_at"] or ""),
        )

    def list_proxies(self) -> list[ProxyConfig]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, name, protocol, host, port, username, password_enc, created_at, updated_at "
                "FROM proxies ORDER BY id ASC"
            ).fetchall()
        result: list[ProxyConfig] = []
        for row in rows:
            try:
                result.append(self._row_to_proxy(row))
            except Exception:
                continue
        return result

    def get_proxy(self, proxy_id: int) -> Optional[ProxyConfig]:
        if not proxy_id or proxy_id <= 0:
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, name, protocol, host, port, username, password_enc, created_at, updated_at "
                "FROM proxies WHERE id = ?",
                (int(proxy_id),),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_proxy(row)

    def create_proxy(
        self,
        *,
        name: str,
        protocol: str,
        host: str,
        port: int,
        username: str = "",
        password: str = "",
    ) -> ProxyConfig:
        now = self._utc_now_iso()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO proxies(name, protocol, host, port, username, password_enc, created_at, updated_at)
                VALUES(?, ?, ?, ?, ?, '', ?, ?)
                """,
                (name, protocol, host, int(port), username, now, now),
            )
            pid = int(cursor.lastrowid)
            enc_pass = (
                self.crypto.encrypt_secret(password, aad=f"proxy:{pid}:password")
                if (username and password)
                else ""
            )
            if enc_pass:
                connection.execute("UPDATE proxies SET password_enc = ? WHERE id = ?", (enc_pass, pid))
        return ProxyConfig(
            id=pid,
            name=name,
            protocol=protocol,
            host=host,
            port=int(port),
            username=username,
            password=password if username else "",
            created_at=now,
            updated_at=now,
        )

    def update_proxy(
        self,
        proxy_id: int,
        *,
        name: str,
        protocol: str,
        host: str,
        port: int,
        username: str = "",
        password: Optional[str] = None,
        clear_password: bool = False,
    ) -> Optional[ProxyConfig]:
        existing = self.get_proxy(proxy_id)
        if not existing:
            return None
        if not username or clear_password:
            final_password = ""
        elif password:
            final_password = password
        else:
            final_password = existing.password
        enc_pass = (
            self.crypto.encrypt_secret(final_password, aad=f"proxy:{proxy_id}:password")
            if final_password
            else ""
        )
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE proxies
                SET name = ?, protocol = ?, host = ?, port = ?, username = ?, password_enc = ?, updated_at = ?
                WHERE id = ?
                """,
                (name, protocol, host, int(port), username, enc_pass, now, int(proxy_id)),
            )
        return self.get_proxy(proxy_id)

    def delete_proxy(self, proxy_id: int) -> bool:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM proxies WHERE id = ?", (int(proxy_id),))
        return cursor.rowcount > 0

    # ---- MCP OAuth 2.1 Storage (Interactions, Grants, Codes, Opaque Tokens) ----

    def create_oauth_interaction(self, uid: str, payload: dict[str, Any], expires_at: float) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO mcp_oauth_interactions(uid, payload, expires_at, consumed)
                VALUES(?, ?, ?, 0)
                """,
                (uid, json.dumps(payload, ensure_ascii=False), float(expires_at)),
            )

    def get_oauth_interaction(self, uid: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT uid, payload, expires_at, consumed FROM mcp_oauth_interactions WHERE uid = ?",
                (uid,),
            ).fetchone()
        if row is None:
            return None
        if int(row["consumed"]) != 0 or float(row["expires_at"]) <= time.time():
            return None
        try:
            data = json.loads(str(row["payload"]))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def consume_oauth_interaction(self, uid: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE mcp_oauth_interactions SET consumed = 1 WHERE uid = ? AND consumed = 0",
                (uid,),
            )
        return cursor.rowcount > 0

    def create_oauth_authorization(
        self,
        *,
        grant_id: str,
        client_id: str,
        client_name: str,
        resource: str,
        scopes: list[str],
        scope_mode: str,
        allowed_groups: list[str],
        allowed_accounts: list[str],
        include_locked: bool,
    ) -> dict[str, Any]:
        now = self._utc_now_iso()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO mcp_oauth_authorizations(
                    grant_id, client_id, client_name, resource, scopes,
                    scope_mode, allowed_groups, allowed_accounts, include_locked,
                    created_at, last_used_at, revoked_at, revoke_reason
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '')
                """,
                (
                    grant_id,
                    client_id,
                    client_name,
                    resource,
                    json.dumps(scopes, ensure_ascii=False),
                    scope_mode,
                    json.dumps(allowed_groups, ensure_ascii=False),
                    json.dumps(allowed_accounts, ensure_ascii=False),
                    1 if include_locked else 0,
                    now,
                ),
            )
            authz_id = int(cursor.lastrowid)
        return {
            "id": authz_id,
            "grant_id": grant_id,
            "client_id": client_id,
            "client_name": client_name,
            "resource": resource,
            "scopes": scopes,
            "scope_mode": scope_mode,
            "allowed_groups": allowed_groups,
            "allowed_accounts": allowed_accounts,
            "include_locked": include_locked,
            "created_at": now,
            "last_used_at": "",
            "revoked_at": "",
            "revoke_reason": "",
        }

    def _row_to_authz(self, row: sqlite3.Row) -> dict[str, Any]:
        def _load_list(val: Any) -> list[str]:
            try:
                parsed = json.loads(str(val or "[]"))
                return [str(x) for x in parsed if str(x).strip()] if isinstance(parsed, list) else []
            except Exception:
                return []

        return {
            "id": int(row["id"]),
            "grant_id": str(row["grant_id"]),
            "client_id": str(row["client_id"]),
            "client_name": str(row["client_name"] or ""),
            "resource": str(row["resource"]),
            "scopes": _load_list(row["scopes"]),
            "scope_mode": str(row["scope_mode"] or "all"),
            "allowed_groups": _load_list(row["allowed_groups"]),
            "allowed_accounts": _load_list(row["allowed_accounts"]),
            "include_locked": bool(row["include_locked"]),
            "created_at": str(row["created_at"] or ""),
            "last_used_at": str(row["last_used_at"] or ""),
            "revoked_at": str(row["revoked_at"] or ""),
            "revoke_reason": str(row["revoke_reason"] or ""),
        }

    def find_oauth_authorization_by_grant(self, grant_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM mcp_oauth_authorizations WHERE grant_id = ?",
                (grant_id,),
            ).fetchone()
        return self._row_to_authz(row) if row is not None else None

    def find_oauth_authorization_by_id(self, authz_id: int) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM mcp_oauth_authorizations WHERE id = ?",
                (int(authz_id),),
            ).fetchone()
        return self._row_to_authz(row) if row is not None else None

    def list_oauth_authorizations(self, limit: int = 200) -> list[dict[str, Any]]:
        cutoff_iso = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)).replace(tzinfo=None).isoformat()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM mcp_oauth_authorizations
                WHERE revoked_at = '' OR revoked_at >= ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (cutoff_iso, int(limit)),
            ).fetchall()
        return [self._row_to_authz(row) for row in rows]

    def touch_oauth_authorization(self, authz_id: int) -> None:
        now = self._utc_now_iso()
        one_min_ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).replace(tzinfo=None).isoformat()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE mcp_oauth_authorizations
                SET last_used_at = ?
                WHERE id = ? AND revoked_at = '' AND (last_used_at = '' OR last_used_at < ?)
                """,
                (now, int(authz_id), one_min_ago),
            )

    def revoke_oauth_grant(self, grant_id: str, reason: str = "user") -> bool:
        now = self._utc_now_iso()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE mcp_oauth_authorizations
                SET revoked_at = ?, revoke_reason = ?
                WHERE grant_id = ? AND revoked_at = ''
                """,
                (now, reason, grant_id),
            )
            connection.execute("DELETE FROM mcp_oauth_tokens WHERE grant_id = ?", (grant_id,))
            connection.execute("UPDATE mcp_oauth_codes SET consumed = 1 WHERE grant_id = ?", (grant_id,))
        return cursor.rowcount > 0

    def store_oauth_code(self, code_hash: str, grant_id: str, payload: dict[str, Any], expires_at: float) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO mcp_oauth_codes(code_hash, grant_id, payload, expires_at, consumed)
                VALUES(?, ?, ?, ?, 0)
                """,
                (code_hash, grant_id, json.dumps(payload, ensure_ascii=False), float(expires_at)),
            )

    def consume_oauth_code(self, code_hash: str) -> tuple[str, dict[str, Any] | None]:
        """
        Atomically consume an authorization code.
        Returns ("ok", payload), ("not_found", None), ("expired", payload), or ("replayed", payload).
        """
        with self._connect() as connection:
            row = connection.execute(
                "SELECT grant_id, payload, expires_at, consumed FROM mcp_oauth_codes WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            if row is None:
                return "not_found", None
            try:
                payload = json.loads(str(row["payload"]))
            except Exception:
                payload = {"grant_id": str(row["grant_id"])}
            if int(row["consumed"]) != 0:
                return "replayed", payload
            cursor = connection.execute(
                "UPDATE mcp_oauth_codes SET consumed = 1 WHERE code_hash = ? AND consumed = 0",
                (code_hash,),
            )
            if cursor.rowcount == 0:
                return "replayed", payload
            if float(row["expires_at"]) <= time.time():
                return "expired", payload
            return "ok", payload

    def store_oauth_token(
        self,
        *,
        token_hash: str,
        token_kind: str,
        grant_id: str,
        client_id: str,
        resource: str,
        scopes: list[str],
        expires_at: float,
    ) -> None:
        now = self._utc_now_iso()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO mcp_oauth_tokens(
                    token_hash, token_kind, grant_id, client_id, resource, scopes, expires_at, consumed, created_at
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    token_hash,
                    token_kind,
                    grant_id,
                    client_id,
                    resource,
                    json.dumps(scopes, ensure_ascii=False),
                    float(expires_at),
                    now,
                ),
            )

    def find_oauth_token(self, token_hash: str, *, token_kind: Optional[str] = None) -> dict[str, Any] | None:
        with self._connect() as connection:
            if token_kind:
                row = connection.execute(
                    "SELECT * FROM mcp_oauth_tokens WHERE token_hash = ? AND token_kind = ?",
                    (token_hash, token_kind),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM mcp_oauth_tokens WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
        if row is None:
            return None
        try:
            scopes = json.loads(str(row["scopes"]))
        except Exception:
            scopes = []
        return {
            "token_hash": str(row["token_hash"]),
            "token_kind": str(row["token_kind"]),
            "grant_id": str(row["grant_id"]),
            "client_id": str(row["client_id"]),
            "resource": str(row["resource"]),
            "scopes": [str(x) for x in scopes if str(x).strip()],
            "expires_at": float(row["expires_at"]),
            "consumed": bool(row["consumed"]),
            "created_at": str(row["created_at"] or ""),
        }

    def consume_refresh_token(self, token_hash: str) -> tuple[str, dict[str, Any] | None]:
        """
        Atomically consume a refresh token for rotation.
        Returns ("ok", token_row), ("not_found", None), ("expired", token_row), or ("replayed", token_row).
        """
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM mcp_oauth_tokens WHERE token_hash = ? AND token_kind = 'refresh'",
                (token_hash,),
            ).fetchone()
            if row is None:
                return "not_found", None
            try:
                scopes = json.loads(str(row["scopes"]))
            except Exception:
                scopes = []
            record = {
                "token_hash": str(row["token_hash"]),
                "token_kind": str(row["token_kind"]),
                "grant_id": str(row["grant_id"]),
                "client_id": str(row["client_id"]),
                "resource": str(row["resource"]),
                "scopes": [str(x) for x in scopes if str(x).strip()],
                "expires_at": float(row["expires_at"]),
                "consumed": bool(row["consumed"]),
            }
            if int(row["consumed"]) != 0:
                return "replayed", record
            cursor = connection.execute(
                "UPDATE mcp_oauth_tokens SET consumed = 1 WHERE token_hash = ? AND token_kind = 'refresh' AND consumed = 0",
                (token_hash,),
            )
            if cursor.rowcount == 0:
                return "replayed", record
            if float(row["expires_at"]) <= time.time():
                return "expired", record
            return "ok", record
