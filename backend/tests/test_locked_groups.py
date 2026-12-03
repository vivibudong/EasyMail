from __future__ import annotations

from pathlib import Path

import pytest

from app.manager import MailManager
from app.models import GroupDefinition, MailAccount
from app.storage import SqliteStorage


def test_locked_group_blocks_mutations_and_restore_skips_relogin(tmp_path: Path):
    storage = SqliteStorage(tmp_path)
    manager = MailManager(storage)

    with manager.lock:
        manager.settings.custom_groups = [
            GroupDefinition(name="Vault", color="#FADBD8", priority=1, locked=True),
            GroupDefinition(name="Normal", color="#D6EAF8", priority=2, locked=False),
        ]
        manager.settings.backup_directory = str(tmp_path / "backups")
        manager.accounts = [
            MailAccount(email="vault@outlook.com", group_name="Vault", status="待登录"),
            MailAccount(email="normal@outlook.com", group_name="Normal", status="待登录"),
        ]
        storage.save_settings(manager.settings)
        storage.save_accounts(manager.accounts)

    # Deleting locked account must raise
    with pytest.raises(ValueError, match="上锁"):
        manager.delete_accounts({"vault@outlook.com"})

    # Moving locked account to another group must raise
    with pytest.raises(ValueError, match="上锁"):
        manager.assign_group("vault@outlook.com", "Normal")

    # Backup + restore must enqueue ONLY unlocked accounts and skip locked ones!
    backup_info = manager.backup_accounts_now(trigger_source="test")
    zip_bytes = Path(backup_info["path"]).read_bytes()

    queued_emails: list[str] = []

    def fake_enqueue_login(account: MailAccount, priority: int = 50):
        queued_emails.append(account.email)

    manager.enqueue_login = fake_enqueue_login  # type: ignore[method-assign]
    result = manager.restore_backup(zip_bytes)
    assert result["accounts"] == 2
    assert result["skipped_locked"] == 1
    assert result["queued_login"] == 1
    assert queued_emails == ["normal@outlook.com"]
    assert "vault@outlook.com" not in queued_emails
