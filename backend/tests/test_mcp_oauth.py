from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
import urllib.parse

import pytest

from app.code_extractor import extract_verification_codes
from app.models import GroupDefinition, MailAccount, MailItem
from app.net_guard import OutboundError, parse_outbound_url, safe_fetch
from tests.conftest import admin_login


def _pkce_pair() -> tuple[str, str]:
    verifier = "v" * 64 + "AbCdEf0123456789"
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _extract_csrf(html_text: str) -> str:
    m = re.search(r'name="csrf"\s+value="([^"]+)"', html_text)
    assert m, f"CSRF token not found in HTML:\n{html_text[:500]}"
    return m.group(1)


def _seed_groups_and_mails(app_main):
    with app_main.manager.lock:
        app_main.manager.settings.custom_groups = [
            GroupDefinition(name="Work", color="#D6EAF8", priority=1, locked=False),
            GroupDefinition(name="Personal", color="#D4EFDF", priority=2, locked=False),
            GroupDefinition(name="Vault", color="#FADBD8", priority=3, locked=True),
        ]
        work_mail = MailItem(
            account_email="work@outlook.com",
            msg_id=b"101",
            folder="INBOX",
            local_key="work@outlook.com|INBOX|101",
            subject="Work OTP 654321",
            from_text="noreply@work.example",
            date_text="2026-12-03 10:00:00",
            date_value=dt.datetime(2026, 12, 3, 10, 0, 0),
            is_unread=True,
            body_text="Your verification code is 654321.",
            verification_codes=extract_verification_codes(
                subject="Work OTP 654321",
                from_text="noreply@work.example",
                body_text="Your verification code is 654321.",
            ),
        )
        personal_mail = MailItem(
            account_email="personal@outlook.com",
            msg_id=b"202",
            folder="INBOX",
            local_key="personal@outlook.com|INBOX|202",
            subject="Personal newsletter",
            from_text="news@personal.example",
            date_text="2026-12-03 09:00:00",
            date_value=dt.datetime(2026, 12, 3, 9, 0, 0),
            is_unread=True,
            body_text="Private personal content",
        )
        vault_mail = MailItem(
            account_email="vault@outlook.com",
            msg_id=b"303",
            folder="INBOX",
            local_key="vault@outlook.com|INBOX|303",
            subject="Vault Secret 999888",
            from_text="bank@vault.example",
            date_text="2026-12-03 08:00:00",
            date_value=dt.datetime(2026, 12, 3, 8, 0, 0),
            is_unread=True,
            body_text="Top secret vault verification code is 999888",
            verification_codes=extract_verification_codes(
                subject="Vault Secret 999888",
                from_text="bank@vault.example",
                body_text="Top secret vault verification code is 999888",
            ),
        )
        app_main.manager.accounts = [
            MailAccount(email="work@outlook.com", group_name="Work", status="登录成功", note="Work box", mails=[work_mail]),
            MailAccount(email="personal@outlook.com", group_name="Personal", status="登录成功", mails=[personal_mail]),
            MailAccount(email="vault@outlook.com", group_name="Vault", status="登录成功", mails=[vault_mail]),
        ]
        app_main.manager.rebuild_mail_pool()
        app_main.storage.save_settings(app_main.manager.settings)
        app_main.storage.save_accounts(app_main.manager.accounts)


def _enable_oauth_with_muse_client(client, secret: str = ""):
    admin_login(client)
    resp = client.put(
        "/api/mcp-oauth/settings",
        json={
            "enabled": True,
            "public_url": "https://mail.example.test",
            "scope_challenge": "http",
            "clients": [
                {
                    "type": "static",
                    "client_id": "meta-muse-client",
                    "name": "Meta Muse",
                    "redirect_uris": ["https://muse.meta.ai/oauth/callback"],
                    "client_secret": secret,
                }
            ],
        },
        headers={"X-EasyMail": "1"},
    )
    assert resp.status_code == 200, resp.text
    client.cookies.clear()


def _complete_oauth_flow(
    client,
    *,
    client_id: str = "meta-muse-client",
    redirect_uri: str = "https://muse.meta.ai/oauth/callback",
    scope: str = "mail:read mail:receive offline_access",
    grant_scopes: list[str] | None = None,
    scope_mode: str = "groups",
    groups: list[str] | None = None,
    include_locked: bool = False,
):
    verifier, challenge = _pkce_pair()
    state = "state-xyz-123"
    auth_resp = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "scope": scope,
            "state": state,
            "resource": "https://mail.example.test/mcp",
        },
        follow_redirects=False,
    )
    assert auth_resp.status_code == 303, auth_resp.text
    inter_path = auth_resp.headers["location"]
    assert inter_path.startswith("/oauth/interaction/")

    # Step 1: Load interaction (renders login if not logged in, or directly consent if session cookie exists)
    page = client.get(inter_path)
    assert page.status_code == 200
    if "登录 EasyMail" in page.text:
        csrf1 = _extract_csrf(page.text)
        login_post = client.post(
            f"{inter_path}/login",
            data={
                "csrf": csrf1,
                "email": "admin@test.local",
                "password": "TestAdminPass12345!",
            },
            headers={"Origin": "https://mail.example.test", "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert login_post.status_code == 303, login_post.text
        consent_page = client.get(inter_path)
    else:
        consent_page = page

    assert consent_page.status_code == 200
    assert "Meta Muse" in consent_page.text
    csrf2 = _extract_csrf(consent_page.text)

    # Step 4: Confirm consent
    form_fields: list[tuple[str, str]] = [
        ("csrf", csrf2),
        ("scope_mode", scope_mode),
    ]
    for s in (grant_scopes or ["mail:read"]):
        form_fields.append(("scope", s))
    for g in (groups or ["Work"]):
        form_fields.append(("group", g))
    if include_locked:
        form_fields.append(("include_locked", "1"))

    confirm_post = client.post(
        f"{inter_path}/confirm",
        content=urllib.parse.urlencode(form_fields),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://mail.example.test",
            "Sec-Fetch-Site": "same-origin",
        },
        follow_redirects=False,
    )
    assert confirm_post.status_code == 303, confirm_post.text
    loc = confirm_post.headers["location"]
    parsed = urllib.parse.urlparse(loc)
    qs = urllib.parse.parse_qs(parsed.query)
    assert loc.startswith(redirect_uri)
    assert qs["state"] == [state]
    assert qs["iss"] == ["https://mail.example.test"]
    return qs["code"][0], verifier


def test_discovery_challenge_and_authorize_validation(isolated_env):
    app_main, client = isolated_env
    _enable_oauth_with_muse_client(client)

    # Unauthenticated POST/GET /mcp returns 401 with RFC 9728 WWW-Authenticate
    r401 = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r401.status_code == 401
    www = r401.headers.get("www-authenticate", "")
    assert 'resource_metadata="https://mail.example.test/.well-known/oauth-protected-resource/mcp"' in www

    r401_get = client.get("/mcp")
    assert r401_get.status_code == 401

    # RFC 9728 Protected Resource Metadata
    prm = client.get("/.well-known/oauth-protected-resource/mcp")
    assert prm.status_code == 200
    prm_data = prm.json()
    assert prm_data["resource"] == "https://mail.example.test/mcp"
    assert prm_data["authorization_servers"] == ["https://mail.example.test"]
    assert "mail:read" in prm_data["scopes_supported"]
    assert "mail:send" not in prm_data["scopes_supported"]
    assert "mail:delete" not in prm_data["scopes_supported"]

    # RFC 8414 Authorization Server Metadata & JWKS
    asm = client.get("/.well-known/oauth-authorization-server")
    assert asm.status_code == 200
    asm_data = asm.json()
    assert asm_data["issuer"] == "https://mail.example.test"
    assert asm_data["code_challenge_methods_supported"] == ["S256"]
    assert asm_data["authorization_response_iss_parameter_supported"] is True

    jwks = client.get("/oauth/jwks")
    assert jwks.status_code == 200
    assert len(jwks.json()["keys"]) == 1

    # Unknown client_id -> HTML 400 (NEVER redirect)
    bad_client = client.get(
        "/oauth/authorize",
        params={"response_type": "code", "client_id": "evil-app", "redirect_uri": "https://evil.test/cb"},
        follow_redirects=False,
    )
    assert bad_client.status_code == 400

    # Mismatched redirect_uri -> HTML 400 (NEVER redirect)
    bad_redir = client.get(
        "/oauth/authorize",
        params={"response_type": "code", "client_id": "meta-muse-client", "redirect_uri": "https://evil.test/cb"},
        follow_redirects=False,
    )
    assert bad_redir.status_code == 400

    # Missing PKCE S256 -> redirects to registered callback with error=invalid_request
    bad_pkce = client.get(
        "/oauth/authorize",
        params={
            "response_type": "code",
            "client_id": "meta-muse-client",
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_challenge": "short",
            "code_challenge_method": "plain",
            "state": "s1",
        },
        follow_redirects=False,
    )
    assert bad_pkce.status_code == 303
    assert "error=invalid_request" in bad_pkce.headers["location"]


def test_full_oauth_mcp_isolation_replay_rotation_and_revoke(isolated_env):
    app_main, client = isolated_env
    _seed_groups_and_mails(app_main)
    _enable_oauth_with_muse_client(client)

    # Wrong code_verifier fails AND burns the single-use authorization code
    bad_code, bad_verifier = _complete_oauth_flow(
        client,
        scope="mail:read",
        grant_scopes=["mail:read"],
        scope_mode="groups",
        groups=["Work"],
        include_locked=False,
    )
    bad_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "meta-muse-client",
            "code": bad_code,
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_verifier": "wrong-verifier-" + "x" * 40,
        },
    )
    assert bad_tok.status_code == 400
    # Even retrying with the correct verifier after a bad attempt MUST fail (anti-brute-force)
    burned_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "meta-muse-client",
            "code": bad_code,
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_verifier": bad_verifier,
        },
    )
    assert burned_tok.status_code == 400

    # Fresh authorization code with correct PKCE verifier succeeds
    code, verifier = _complete_oauth_flow(
        client,
        scope="mail:read mail:receive mail:organize offline_access",
        grant_scopes=["mail:read"],  # Only grant mail:read, NOT mail:organize!
        scope_mode="groups",
        groups=["Work"],
        include_locked=False,
    )
    tok_resp = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "meta-muse-client",
            "code": code,
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_verifier": verifier,
        },
    )
    assert tok_resp.status_code == 200, tok_resp.text
    tok = tok_resp.json()
    access1 = tok["access_token"]
    refresh1 = tok["refresh_token"]
    assert access1.startswith("emoa_")
    assert refresh1.startswith("emor_")
    assert tok["scope"] == "mail:read"

    # Verify DB stores hashes only, never raw tokens
    with app_main.storage._connect() as conn:
        raw_hashes = [r[0] for r in conn.execute("SELECT token_hash FROM mcp_oauth_tokens").fetchall()]
        assert access1 not in raw_hashes
        assert refresh1 not in raw_hashes

    # MCP initialize
    auth_hdr = {"Authorization": f"Bearer {access1}"}
    init_resp = client.post(
        "/mcp",
        headers=auth_hdr,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
    )
    assert init_resp.status_code == 200
    assert init_resp.json()["result"]["serverInfo"]["name"] == "easymail"

    # MCP tools/list -> NO send and NO delete tools
    tools_resp = client.post("/mcp", headers=auth_hdr, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in tools_resp.json()["result"]["tools"]}
    assert "search_mails" in tool_names
    assert "get_verification_codes" in tool_names
    assert not any("send" in name or "delete" in name for name in tool_names)

    # MCP list_accounts -> ONLY Work group visible (Personal and locked Vault hidden!)
    acc_call = client.post(
        "/mcp",
        headers=auth_hdr,
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_accounts", "arguments": {}}},
    )
    assert acc_call.status_code == 200
    acc_result = acc_call.json()["result"]["structuredContent"]
    emails_seen = [item["email"] for item in acc_result["items"]]
    assert emails_seen == ["work@outlook.com"]

    # MCP get_verification_codes -> finds Work OTP 654321, NEVER leaks Vault secret 999888
    otp_call = client.post(
        "/mcp",
        headers=auth_hdr,
        json={"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_verification_codes", "arguments": {}}},
    )
    assert otp_call.status_code == 200
    otp_items = otp_call.json()["result"]["structuredContent"]["items"]
    assert any(item["code"] == "654321" for item in otp_items)
    assert all(item["account_email"] == "work@outlook.com" for item in otp_items)

    # MCP mark_mails requires mail:organize -> MUST return HTTP 403 insufficient_scope
    scope_403 = client.post(
        "/mcp",
        headers=auth_hdr,
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "mark_mails",
                "arguments": {"local_keys": ["work@outlook.com|INBOX|101"], "action": "mark_read"},
            },
        },
    )
    assert scope_403.status_code == 403
    assert 'error="insufficient_scope"' in scope_403.headers.get("www-authenticate", "")
    assert "mail:organize" in scope_403.headers.get("www-authenticate", "")

    # Refresh token rotation -> issues fresh access2 + refresh2
    rot_resp = client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "meta-muse-client",
            "refresh_token": refresh1,
        },
    )
    assert rot_resp.status_code == 200
    access2 = rot_resp.json()["access_token"]
    refresh2 = rot_resp.json()["refresh_token"]
    assert access2 != access1
    assert refresh2 != refresh1

    # access2 works
    ok2 = client.post("/mcp", headers={"Authorization": f"Bearer {access2}"}, json={"jsonrpc": "2.0", "id": 6, "method": "ping"})
    assert ok2.status_code == 200

    # Replaying ALREADY-USED refresh1 MUST fail AND immediately revoke the ENTIRE grant (including access2)!
    replay = client.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "meta-muse-client",
            "refresh_token": refresh1,
        },
    )
    assert replay.status_code == 400
    assert replay.json()["error"] == "invalid_grant"

    # access2 MUST now be rejected with 401 because grant was auto-revoked on replay!
    after_replay = client.post("/mcp", headers={"Authorization": f"Bearer {access2}"}, json={"jsonrpc": "2.0", "id": 7, "method": "ping"})
    assert after_replay.status_code == 401


def test_code_replay_and_api_token_mcp_and_revoke(isolated_env):
    app_main, client = isolated_env
    _seed_groups_and_mails(app_main)
    _enable_oauth_with_muse_client(client)

    code, verifier = _complete_oauth_flow(client, scope="mail:read", grant_scopes=["mail:read"], scope_mode="all")
    tok1 = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "meta-muse-client",
            "code": code,
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_verifier": verifier,
        },
    )
    assert tok1.status_code == 200
    access = tok1.json()["access_token"]

    # Replaying authorization code revokes the grant immediately
    replay = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "meta-muse-client",
            "code": code,
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_verifier": verifier,
        },
    )
    assert replay.status_code == 400
    assert client.post("/mcp", headers={"Authorization": f"Bearer {access}"}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401

    # Also test RFC 7009 revoke endpoint
    code2, verifier2 = _complete_oauth_flow(client, scope="mail:read", grant_scopes=["mail:read"], scope_mode="all")
    tok2 = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "meta-muse-client",
            "code": code2,
            "redirect_uri": "https://muse.meta.ai/oauth/callback",
            "code_verifier": verifier2,
        },
    ).json()["access_token"]
    assert client.post("/mcp", headers={"Authorization": f"Bearer {tok2}"}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200
    rev = client.post("/oauth/revoke", data={"client_id": "meta-muse-client", "token": tok2})
    assert rev.status_code == 200
    assert client.post("/mcp", headers={"Authorization": f"Bearer {tok2}"}, json={"jsonrpc": "2.0", "id": 2, "method": "ping"}).status_code == 401

    # Bearer em_xxx API Token works on /mcp too (Claude Code / Cursor)
    admin_login(client)
    api_tok = client.post(
        "/api/api-tokens",
        json={"name": "claude-code", "scopes": ["read:accounts", "read:mails"]},
        headers={"X-EasyMail": "1"},
    ).json()["data"]["token"]
    mcp_api = client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {api_tok}"},
        json={"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "get_overview", "arguments": {}}},
    )
    assert mcp_api.status_code == 200
    assert mcp_api.json()["result"]["structuredContent"]["total_accounts"] == 3


def test_ssrf_net_guard_blocks_internal_targets(monkeypatch):
    import socket
    from app.proxy_support import ProxyConfig

    with pytest.raises(OutboundError):
        parse_outbound_url("http://example.com/meta.json", https_only=True)
    with pytest.raises(OutboundError):
        parse_outbound_url("file:///etc/passwd", https_only=False)
    for blocked_url in [
        "https://127.0.0.1/meta.json",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/internal",
        "https://[::1]/meta.json",
    ]:
        with pytest.raises(OutboundError):
            safe_fetch(blocked_url, https_only=True, allow_private=False, timeout=2.0)

    # Proxy mode MUST ALSO reject domains that resolve to private/reserved IPs!
    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "rebind.evil.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    dummy_proxy = ProxyConfig(id=1, name="p", protocol="socks5", host="127.0.0.1", port=1080)
    with pytest.raises(OutboundError, match="内网或保留地址"):
        safe_fetch("https://rebind.evil.test/oauth-client.json", https_only=True, allow_private=False, proxy=dummy_proxy)

    # Proxy mode MUST pin the validated public IP when opening the proxy socket (closing DNS rebinding window)
    from app import net_guard as ng_mod

    seen_proxy_targets: list[tuple[str, int]] = []

    def fake_open_proxy_socket(proxy_cfg, target_host, target_port, timeout=15.0):
        seen_proxy_targets.append((target_host, target_port))
        raise RuntimeError("sentinel-stop-after-pin-check")

    monkeypatch.setattr(ng_mod, "open_proxy_socket", fake_open_proxy_socket)
    with pytest.raises(OutboundError, match="sentinel-stop-after-pin-check"):
        safe_fetch("https://public.example.test/oauth-client.json", https_only=True, allow_private=False, proxy=dummy_proxy)
    assert seen_proxy_targets == [("93.184.216.34", 443)]
