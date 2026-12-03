from __future__ import annotations

import datetime as dt
import io
import zipfile

from app.config import config
from app.models import MailAccount, MailItem
from tests.conftest import admin_login


def test_cookie_auth_csrf_and_session_epoch_logout(isolated_env):
    app_main, client = isolated_env

    # Login sets HttpOnly em_session cookie
    resp = admin_login(client)
    set_cookie = resp.headers.get("set-cookie", "")
    assert "em_session=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    raw_jwt = resp.json()["data"]["token"]

    # GET works via cookie alone
    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["data"]["user"]["email"] == "admin@test.local"

    # Cookie write request WITHOUT X-EasyMail: 1 MUST be rejected with 403 CSRF error
    csrf_fail = client.post("/api/groups", json={"name": "NoCsrfGroup"})
    assert csrf_fail.status_code == 403

    # Cookie write request WITH X-EasyMail: 1 succeeds
    csrf_ok = client.post(
        "/api/groups",
        json={"name": "WithCsrfGroup"},
        headers={"X-EasyMail": "1"},
    )
    assert csrf_ok.status_code == 200

    # Logout rotates session_epoch -> old JWT immediately invalid (401) even via Bearer header!
    old_epoch = config.session_epoch
    logout_resp = client.post("/api/auth/logout", headers={"X-EasyMail": "1"})
    assert logout_resp.status_code == 200
    assert config.session_epoch == old_epoch + 1

    revoked_check = client.get("/api/auth/me", headers={"Authorization": f"Bearer {raw_jwt}"})
    assert revoked_check.status_code == 401


def test_login_rate_limit_ignores_spoofed_xff_when_trust_proxy_false(isolated_env):
    app_main, client = isolated_env
    config.trust_proxy = False

    # Send 10 failed logins with different spoofed X-Forwarded-For headers
    for i in range(10):
        resp = client.post(
            "/api/auth/login",
            json={"email": f"wrong{i}@test.local", "password": "wrong"},
            headers={"X-Forwarded-For": f"203.0.113.{i + 1}", "X-EasyMail": "1"},
        )
        assert resp.status_code == 401

    # 11th request from same peer with another spoofed XFF MUST hit 429 (cannot bypass!)
    blocked = client.post(
        "/api/auth/login",
        json={"email": "admin@test.local", "password": "TestAdminPass12345!"},
        headers={"X-Forwarded-For": "198.51.100.99", "X-EasyMail": "1"},
    )
    assert blocked.status_code == 429


def test_login_rate_limit_per_account_when_trust_proxy_true(isolated_env):
    app_main, client = isolated_env
    config.trust_proxy = True
    config.trusted_proxy_hops = 1

    # Even from 30 different real client IPs behind a trusted proxy, per-account limit blocks brute-force
    for i in range(30):
        resp = client.post(
            "/api/auth/login",
            json={"email": "admin@test.local", "password": f"wrong-{i}"},
            headers={"X-Forwarded-For": f"198.51.100.{i + 1}", "X-EasyMail": "1"},
        )
        assert resp.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"email": "admin@test.local", "password": "TestAdminPass12345!"},
        headers={"X-Forwarded-For": "198.51.100.250", "X-EasyMail": "1"},
    )
    assert blocked.status_code == 429


def test_v1_overview_hides_all_secrets_and_admin_masks_write_only(isolated_env):
    app_main, client = isolated_env
    admin_login(client)

    # Save settings with real Telegram bot token and Translate API key
    dash = client.get("/api/dashboard/state").json()["data"]
    settings_payload = dict(dash["settings"])
    settings_payload["telegram_bot_token"] = "999888777:SUPER_SECRET_BOT_TOKEN_XYZ"
    settings_payload["telegram_chat_id"] = "123456789"
    settings_payload["translate_api_key"] = "sk-super-secret-translate-key-999"

    save_resp = client.put("/api/settings", json=settings_payload, headers={"X-EasyMail": "1"})
    assert save_resp.status_code == 200
    saved = save_resp.json()["data"]

    # Admin API MUST NOT return plaintext secrets; returns masked hint + boolean flag
    assert saved["telegram_bot_token"] == ""
    assert saved["telegram_has_bot_token"] is True
    assert "SUPER_SECRET" not in saved["telegram_bot_token_masked"]
    assert saved["translate_api_key"] == ""
    assert saved["translate_has_api_key"] is True
    assert "super-secret" not in saved["translate_api_key_masked"]

    # Saving again with empty secret fields MUST preserve existing secrets
    save_again = client.put("/api/settings", json=saved, headers={"X-EasyMail": "1"})
    assert save_again.status_code == 200
    assert app_main.manager.settings.telegram_bot_token == "999888777:SUPER_SECRET_BOT_TOKEN_XYZ"
    assert app_main.manager.settings.translate_api_key == "sk-super-secret-translate-key-999"

    # Create read:accounts API token and verify admin:tokens is NOT offered
    tokens_meta = client.get("/api/api-tokens").json()["data"]
    assert "admin:tokens" not in tokens_meta["available_scopes"]

    tok_resp = client.post(
        "/api/api-tokens",
        json={"name": "readonly-check", "scopes": ["read:accounts", "read:mails"]},
        headers={"X-EasyMail": "1"},
    )
    assert tok_resp.status_code == 200
    api_token = tok_resp.json()["data"]["token"]

    # /api/v1/overview MUST NEVER leak any secrets or notification/proxy config
    ov_resp = client.get("/api/v1/overview", headers={"Authorization": f"Bearer {api_token}"})
    assert ov_resp.status_code == 200
    ov_text = ov_resp.text
    assert "SUPER_SECRET" not in ov_text
    assert "999888777" not in ov_text
    assert "123456789" not in ov_text
    assert "translate_api_key" not in ov_text
    assert "telegram_bot_token" not in ov_text
    assert "telegram_chat_id" not in ov_text

    # Explicit clear removes secret
    saved["clear_telegram_bot_token"] = True
    clear_resp = client.put("/api/settings", json=saved, headers={"X-EasyMail": "1"})
    assert clear_resp.status_code == 200
    assert clear_resp.json()["data"]["telegram_has_bot_token"] is False
    assert app_main.manager.settings.telegram_bot_token == ""
    assert app_main.manager.settings.translate_api_key == "sk-super-secret-translate-key-999"


def test_upload_limits_zip_bomb_and_slash_local_key(isolated_env):
    app_main, client = isolated_env
    admin_login(client)

    # Oversized import (>10MB) -> HTTP 413
    big_bytes = b"a" * (10 * 1024 * 1024 + 128)
    resp_413 = client.post(
        "/api/accounts/import",
        files={"file": ("huge.txt", big_bytes, "text/plain")},
        headers={"X-EasyMail": "1"},
    )
    assert resp_413.status_code == 413

    # ZIP path traversal rejected
    trav_buf = io.BytesIO()
    with zipfile.ZipFile(trav_buf, "w") as zf:
        zf.writestr("../evil.txt", "pwned")
    resp_trav = client.post(
        "/api/backup/restore",
        files={"file": ("evil.zip", trav_buf.getvalue(), "application/zip")},
        headers={"X-EasyMail": "1"},
    )
    assert resp_trav.status_code == 400

    # ZIP bomb (>50MB uncompressed in tiny compressed ZIP) rejected
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("accounts.json", b"0" * (51 * 1024 * 1024))
    resp_bomb = client.post(
        "/api/backup/restore",
        files={"file": ("bomb.zip", bomb_buf.getvalue(), "application/zip")},
        headers={"X-EasyMail": "1"},
    )
    assert resp_bomb.status_code == 400

    # /api/v1/mails/{local_key:path} supports slashes in local_key (e.g. slash@outlook.com|Archive/2026|42)
    with app_main.manager.lock:
        acc = MailAccount(email="slash@outlook.com", status="登录成功")
        item = MailItem(
            account_email="slash@outlook.com",
            msg_id=b"42",
            folder="Archive/2026",
            local_key="slash@outlook.com|Archive/2026|42",
            subject="Slash folder test",
            from_text="sender@example.com",
            date_text="2026-12-01 10:00:00",
            date_value=dt.datetime(2026, 12, 1, 10, 0, 0),
            body_text="Hello from nested folder",
        )
        acc.mails = [item]
        app_main.manager.accounts = [acc]
        app_main.manager.rebuild_mail_pool()

    tok = client.post(
        "/api/api-tokens",
        json={"name": "mail-read", "scopes": ["read:mails"]},
        headers={"X-EasyMail": "1"},
    ).json()["data"]["token"]

    mail_resp = client.get(
        "/api/v1/mails/slash@outlook.com|Archive/2026|42",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert mail_resp.status_code == 200, mail_resp.text
    assert mail_resp.json()["data"]["mail"]["subject"] == "Slash folder test"
