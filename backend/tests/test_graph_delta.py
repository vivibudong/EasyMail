from __future__ import annotations

from pathlib import Path

from app import imap_logic
from app.manager import MailManager
from app.models import AppSettings, MailAccount, normalize_group_receive_intervals
from app.storage import SqliteStorage


def test_group_receive_interval_allows_1min_while_global_stays_safe(tmp_path: Path):
    normalized = normalize_group_receive_intervals({"私有组": 1, "批量组": 1440, "关闭组": 0, "超上限": 99999})
    assert normalized == {"私有组": 1, "批量组": 1440, "关闭组": 0, "超上限": 10080}

    storage = SqliteStorage(tmp_path)
    manager = MailManager(storage)
    settings = AppSettings(
        auto_receive_interval_minutes=10,  # Global default below 30 clamped to 30
        auto_receive_group_intervals={"私有组": 1, "暂停组": 0},
    )
    assert manager._effective_group_receive_interval("私有组", settings) == 1
    assert manager._effective_group_receive_interval("暂停组", settings) == 0
    assert manager._effective_group_receive_interval("未分组", settings) == 30


def test_graph_delta_sync_bootstrap_updates_removals_and_410_reset(tmp_path: Path, monkeypatch):
    storage = SqliteStorage(tmp_path)
    account = MailAccount(
        email="vip@outlook.com",
        auth_code_or_client_id="cid",
        token="M.C107_VIP",
        auth_method="Graph API",
    )
    storage.upsert_account(account)

    monkeypatch.setattr(imap_logic, "get_graph_access_token", lambda acc: ("fake-graph-token", "OK"))

    calls: list[tuple[str, dict | None]] = []

    def fake_graph_api_request(path, access_token, *, method="GET", json_body=None, timeout=20, raw_bytes=False, extra_headers=None):
        calls.append((path, extra_headers))
        # Phase 3: Expired tok2 returns HTTP 410 -> triggers automatic reset & retry
        if path.endswith("$deltatoken=tok2"):
            return None, 410, {}, "HTTP 410: SyncStateNotFound"
        # Phase 2: Incremental delta using tok1 -> m1 read/unflagged (partial!), m2 @removed, m3 added
        if path.endswith("$deltatoken=tok1"):
            return (
                {
                    "value": [
                        {"id": "m1", "isRead": True, "flag": {"flagStatus": "notFlagged"}},
                        {"id": "m2", "@removed": {"reason": "deleted"}},
                        {
                            "id": "m3",
                            "subject": "OTP 918273",
                            "from": {"emailAddress": {"name": "Auth", "address": "auth@example.com"}},
                            "receivedDateTime": "2026-12-03T06:05:00Z",
                            "isRead": False,
                            "flag": {"flagStatus": "notFlagged"},
                            "hasAttachments": False,
                        },
                    ],
                    "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?$deltatoken=tok2",
                },
                200,
                {},
                "OK",
            )
        if path.endswith("$deltatoken=junk1") or path.endswith("$deltatoken=junk2"):
            return (
                {
                    "value": [],
                    "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/junkemail/messages/delta?$deltatoken=junk2",
                },
                200,
                {},
                "OK",
            )
        # Phase 1: Initial delta bootstrap for inbox & junkemail
        if "/me/mailFolders/inbox/messages/delta" in path:
            return (
                {
                    "value": [
                        {
                            "id": "m1",
                            "subject": "Welcome VIP",
                            "from": {"emailAddress": {"name": "OpenAI", "address": "noreply@openai.com"}},
                            "receivedDateTime": "2026-12-03T06:00:00Z",
                            "isRead": False,
                            "flag": {"flagStatus": "flagged"},
                            "hasAttachments": True,
                        },
                        {
                            "id": "m2",
                            "subject": "To Be Deleted",
                            "from": {"emailAddress": {"name": "Promo", "address": "promo@example.com"}},
                            "receivedDateTime": "2026-12-03T05:50:00Z",
                            "isRead": False,
                            "flag": {"flagStatus": "notFlagged"},
                            "hasAttachments": False,
                        },
                    ],
                    "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?$deltatoken=tok1",
                },
                200,
                {},
                "OK",
            )
        if "/me/mailFolders/junkemail/messages/delta" in path:
            return (
                {
                    "value": [],
                    "@odata.deltaLink": "https://graph.microsoft.com/v1.0/me/mailFolders/junkemail/messages/delta?$deltatoken=junk1",
                },
                200,
                {},
                "OK",
            )
        return None, 400, {}, "unexpected"

    monkeypatch.setattr(imap_logic, "_graph_api_request", fake_graph_api_request)

    # --- Phase 1: Bootstrap ---
    updated1: dict[str, str] = {}
    unseen1, mails1, msg1 = imap_logic.fetch_mails_via_graph(
        account,
        set(),
        [],
        incremental=True,
        delta_links={},
        updated_delta_links=updated1,
    )
    assert "Delta增量" in msg1
    assert unseen1 == 2
    assert len(mails1) == 2
    by_id1 = {m.msg_id.decode(): m for m in mails1}
    assert by_id1["m1"].is_starred is True
    assert by_id1["m1"].has_attachments is True
    assert updated1["inbox"].endswith("$deltatoken=tok1")
    assert updated1["junkemail"].endswith("$deltatoken=junk1")
    assert calls[0][1] == {"Prefer": "odata.maxpagesize=50"}

    # Persist cursors in SQLite & verify reload
    storage.save_graph_delta_links(account.email, updated1)
    loaded_links = storage.load_graph_delta_links(account.email)
    assert loaded_links == updated1

    # --- Phase 2: Incremental delta (partial update + @removed + new mail) ---
    updated2: dict[str, str] = {}
    unseen2, mails2, msg2 = imap_logic.fetch_mails_via_graph(
        account,
        set(),
        mails1,
        incremental=True,
        delta_links=loaded_links,
        updated_delta_links=updated2,
    )
    assert "Delta增量" in msg2
    by_id2 = {m.msg_id.decode(): m for m in mails2}
    # m2 removed remotely -> deleted from merged list!
    assert "m2" not in by_id2
    # m1 partial update -> preserved original subject & sender, updated is_unread & is_starred!
    assert by_id2["m1"].subject == "Welcome VIP"
    assert "OpenAI" in by_id2["m1"].from_text
    assert by_id2["m1"].is_unread is False
    assert by_id2["m1"].is_starred is False
    # m3 newly arrived
    assert "m3" in by_id2
    assert by_id2["m3"].subject == "OTP 918273"
    assert unseen2 == 1
    assert updated2["inbox"].endswith("$deltatoken=tok2")

    # --- Phase 3: HTTP 410 expired cursor automatically resets and succeeds ---
    updated3: dict[str, str] = {}
    unseen3, mails3, msg3 = imap_logic.fetch_mails_via_graph(
        account,
        set(),
        mails2,
        incremental=True,
        delta_links={"inbox": updated2["inbox"], "junkemail": updated2["junkemail"]},
        updated_delta_links=updated3,
    )
    assert "Delta增量" in msg3
    assert updated3["inbox"].endswith("$deltatoken=tok1")

    # Deleting account cleans up graph_delta_state rows automatically
    storage.delete_accounts_by_emails([account.email])
    assert storage.load_graph_delta_links(account.email) == {}
