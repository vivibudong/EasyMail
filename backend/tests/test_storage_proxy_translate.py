from __future__ import annotations

import datetime as dt
from pathlib import Path

from app import translate as translate_mod
from app.crypto import ENC_PREFIX
from app.models import MailAccount, MailItem
from app.storage import SqliteStorage
from tests.conftest import admin_login


def test_storage_incremental_upsert_delete_and_read_keys(tmp_path: Path):
    storage = SqliteStorage(tmp_path)
    a1 = MailAccount(email="one@outlook.com", password="p1", status="登录成功")
    a2 = MailAccount(email="two@outlook.com", password="p2", status="待登录")
    storage.upsert_accounts([a1, a2])

    loaded = storage.load_accounts()
    assert {a.email for a in loaded} == {"one@outlook.com", "two@outlook.com"}

    # Incremental update of a single account
    a2.status = "登录成功"
    a2.note = "updated"
    storage.upsert_account(a2)
    loaded2 = {a.email: a for a in storage.load_accounts()}
    assert loaded2["two@outlook.com"].status == "登录成功"
    assert loaded2["two@outlook.com"].note == "updated"

    # Incremental read keys
    storage.add_read_keys({"one@outlook.com|INBOX|1", "one@outlook.com|INBOX|2"})
    assert storage.load_read_state() == {"one@outlook.com|INBOX|1", "one@outlook.com|INBOX|2"}
    storage.remove_read_keys({"one@outlook.com|INBOX|1"})
    assert storage.load_read_state() == {"one@outlook.com|INBOX|2"}

    # Incremental delete
    storage.delete_accounts_by_emails(["one@outlook.com"])
    assert [a.email for a in storage.load_accounts()] == ["two@outlook.com"]


def test_proxy_crud_encryption_and_cleanup(isolated_env):
    app_main, client = isolated_env
    admin_login(client)

    # Create proxy with password
    create_resp = client.post(
        "/api/proxies",
        json={
            "name": "Home SOCKS5",
            "protocol": "socks5",
            "host": "127.0.0.1",
            "port": 1080,
            "username": "proxyuser",
            "password": "SuperProxyPassword!",
            "enabled": True,
        },
        headers={"X-EasyMail": "1"},
    )
    assert create_resp.status_code == 200, create_resp.text
    proxy = create_resp.json()["data"]["item"]
    pid = proxy["id"]
    assert proxy["has_password"] is True
    assert "SuperProxyPassword" not in str(proxy)

    # Verify password is encrypted in SQLite
    with app_main.storage._connect() as conn:
        raw_pw = conn.execute("SELECT password_enc FROM proxies WHERE id = ?", (pid,)).fetchone()[0]
        assert raw_pw.startswith(ENC_PREFIX)
        assert "SuperProxyPassword" not in raw_pw

    # Bind proxy to an account & a group
    with app_main.manager.lock:
        acc = MailAccount(email="proxied@outlook.com", group_name="VIP", proxy_id=pid)
        app_main.manager.accounts = [acc]
        app_main.manager.settings.group_proxy_ids = {"VIP": pid}
        app_main.storage.save_accounts(app_main.manager.accounts)
        app_main.storage.save_settings(app_main.manager.settings)

    # Resolve proxy picks account proxy cleanly
    resolved = app_main.manager.resolve_account_proxy(app_main.manager.accounts[0])
    assert resolved is not None
    assert resolved.password == "SuperProxyPassword!"

    # Deleting proxy clears references on accounts and groups
    del_resp = client.delete(f"/api/proxies/{pid}", headers={"X-EasyMail": "1"})
    assert del_resp.status_code == 200
    assert app_main.manager.accounts[0].proxy_id is None
    assert "VIP" not in app_main.manager.settings.group_proxy_ids


def test_paginated_mails_api_and_html_translation(isolated_env, monkeypatch):
    app_main, client = isolated_env
    admin_login(client)

    with app_main.manager.lock:
        acc = MailAccount(
            email="page@outlook.com",
            status="登录成功",
            mails=[
                MailItem(
                    account_email="page@outlook.com",
                    msg_id=str(i).encode(),
                    folder="INBOX",
                    local_key=f"page@outlook.com|INBOX|{i}",
                    subject=f"Mail #{i}",
                    from_text="bot@example.com",
                    date_text=f"2026-12-03 10:{i:02d}:00",
                    date_value=dt.datetime(2026, 12, 3, 10, i, 0),
                    body_text=f"Body {i}",
                )
                for i in range(1, 26)
            ],
        )
        app_main.manager.accounts = [acc]
        app_main.manager.rebuild_mail_pool()

    p1 = client.get("/api/mails", params={"email": "page@outlook.com", "page": 1, "page_size": 10})
    assert p1.status_code == 200, p1.text
    d1 = p1.json()["data"]
    assert d1["total"] == 25
    assert len(d1["items"]) == 10
    assert d1["total_pages"] == 3

    p3 = client.get("/api/mails", params={"email": "page@outlook.com", "page": 3, "page_size": 10})
    assert p3.status_code == 200
    assert len(p3.json()["data"]["items"]) == 5
    assert p3.json()["data"]["page"] == 3

    # Layout-preserving HTML translation (mock external translation API)
    def fake_translate_text(text: str, **kwargs) -> tuple[str, str]:
        out = text.replace("Hello World", "你好世界").replace("Click here", "点击这里")
        return out, "mock"

    monkeypatch.setattr(translate_mod, "translate_text_to_chinese", fake_translate_text)
    sample_html = (
        '<div style="color:red"><p>Hello World</p>'
        '<a href="https://example.com" class="btn">Click here</a>'
        "<style>.btn{color:blue}</style></div>"
    )
    translated_html, provider_used = translate_mod.translate_html_to_chinese(sample_html, provider="free")
    assert provider_used == "mock"
    assert "你好世界" in translated_html
    assert "点击这里" in translated_html
    assert 'href="https://example.com"' in translated_html
    assert 'style="color:red"' in translated_html
    assert ".btn{color:blue}" in translated_html
