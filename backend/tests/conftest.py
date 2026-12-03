from __future__ import annotations

import os
import tempfile

import pytest

# Isolate DATA_DIR before app.main / app.config is imported by any test
_SESSION_DATA_DIR = tempfile.mkdtemp(prefix="easymail_test_data_")
os.environ["DATA_DIR"] = _SESSION_DATA_DIR
os.environ["ADMIN_EMAIL"] = "admin@test.local"
os.environ["ADMIN_PASSWORD"] = "TestAdminPass12345!"
os.environ["COOKIE_SECURE"] = "false"
os.environ["TRUST_PROXY"] = "false"
os.environ["TRUSTED_PROXY_HOPS"] = "1"
os.environ["PUBLIC_URL"] = "https://mail.example.test"


@pytest.fixture(scope="session")
def test_app_module():
    from fastapi.testclient import TestClient
    from app import main as app_main

    client = TestClient(app_main.app, base_url="https://mail.example.test")
    return app_main, client


@pytest.fixture()
def isolated_env(test_app_module):
    """Reset runtime state between API/OAuth/MCP integration tests."""
    app_main, client = test_app_module
    from app.config import config
    from app.models import AppSettings
    from app.security import login_rate_limiter

    config.trust_proxy = False
    config.trusted_proxy_hops = 1
    config.public_url = "https://mail.example.test"
    config.cookie_secure_mode = "false"

    # Reset rate limiters
    login_rate_limiter.reset_all()
    with app_main.oauth_manager.rate_limiter._lock:
        app_main.oauth_manager.rate_limiter._buckets.clear()

    # Clear accounts, mails, read_keys, proxies, oauth grants, settings
    with app_main.manager.lock:
        app_main.manager.accounts = []
        app_main.manager.all_mails.clear()
        app_main.manager.mail_items.clear()
        app_main.manager.local_read_keys = set()
        app_main.manager.queued_login.clear()
        app_main.manager.queued_receive.clear()
        app_main.manager.queued_body.clear()
        app_main.manager._clear_runtime_queues()
        app_main.manager.settings = AppSettings()
        app_main.storage.save_accounts([])
        app_main.storage.clear_mail_cache()
        app_main.storage.clear_read_state()
        app_main.storage.save_settings(app_main.manager.settings)

    with app_main.storage._connect() as conn:
        conn.execute("DELETE FROM proxies")
        conn.execute("DELETE FROM api_tokens")
        conn.execute("DELETE FROM mcp_oauth_interactions")
        conn.execute("DELETE FROM mcp_oauth_codes")
        conn.execute("DELETE FROM mcp_oauth_tokens")
        conn.execute("DELETE FROM mcp_oauth_authorizations")

    app_main.oauth_manager.save_admin_settings(
        {
            "enabled": False,
            "public_url": "https://mail.example.test",
            "fetch_proxy_id": None,
            "scope_challenge": "http",
            "clients": [],
        }
    )

    client.cookies.clear()
    return app_main, client


def admin_login(client, email: str = "admin@test.local", password: str = "TestAdminPass12345!"):
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-EasyMail": "1"},
    )
    assert resp.status_code == 200, resp.text
    return resp
