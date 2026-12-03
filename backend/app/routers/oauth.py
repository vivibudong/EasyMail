from __future__ import annotations

import secrets
import urllib.parse
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from ..auth import (
    clear_session_cookie,
    create_access_token,
    get_current_user,
    get_session_user_optional,
    set_session_cookie,
    should_use_secure_cookie,
)
from ..config import config
from ..manager import MailManager
from ..oauth_server import (
    OAUTH_CSRF_COOKIE,
    OAUTH_INTERACTION_PATH,
    McpOAuthManager,
    _OAuthRedirectError,
    _OAuthTokenError,
    build_callback_url,
    render_consent_page,
    render_error_page,
    render_login_page,
    PAGE_CSP,
)
from ..security import get_client_ip, login_rate_limiter


class McpOAuthClientPayload(BaseModel):
    type: str = "static"
    client_id: str
    name: str = ""
    redirect_uris: list[str] = Field(default_factory=list)
    client_secret: str = ""
    clear_client_secret: bool = False


class McpOAuthSettingsPayload(BaseModel):
    enabled: bool = False
    public_url: str = ""
    fetch_proxy_id: Optional[int] = None
    scope_challenge: str = "http"
    clients: list[McpOAuthClientPayload] = Field(default_factory=list)


class InspectClientPayload(BaseModel):
    client_id: str
    proxy_id: Optional[int] = None


def _html_response(content: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        content=content,
        status_code=status_code,
        headers={
            "Content-Security-Policy": PAGE_CSP,
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


def _issue_oauth_csrf(response: Response, request: Request) -> str:
    token = secrets.token_urlsafe(24)
    response.set_cookie(
        key=OAUTH_CSRF_COOKIE,
        value=token,
        max_age=900,
        httponly=True,
        samesite="strict",
        secure=should_use_secure_cookie(request),
        path=OAUTH_INTERACTION_PATH,
    )
    return token


def _verify_oauth_csrf(request: Request, oauth: McpOAuthManager, form_csrf: str) -> bool:
    issuer = oauth.issuer_url()
    expected_origin = ""
    if issuer:
        parsed = urllib.parse.urlparse(issuer)
        expected_origin = f"{parsed.scheme}://{parsed.netloc}"
    origin = request.headers.get("origin", "").strip()
    if origin and origin != "null" and expected_origin and origin != expected_origin:
        return False
    site = request.headers.get("sec-fetch-site", "").strip()
    if site and site != "same-origin":
        return False
    if origin == "null" and site != "same-origin":
        return False
    cookie_val = request.cookies.get(OAUTH_CSRF_COOKIE, "").strip()
    field_val = str(form_csrf or "").strip()
    if not cookie_val or not field_val:
        return False
    return secrets.compare_digest(cookie_val, field_val)


async def _parse_form_dict(request: Request) -> tuple[dict[str, str], dict[str, list[str]]]:
    ctype = request.headers.get("content-type", "").lower()
    if "application/json" in ctype:
        data = await request.json()
        if not isinstance(data, dict):
            return {}, {}
        single = {str(k): str(v) for k, v in data.items() if v is not None}
        multi = {str(k): ([str(x) for x in v] if isinstance(v, list) else [str(v)]) for k, v in data.items() if v is not None}
        return single, multi
    raw_body = (await request.body()).decode("utf-8", errors="replace")
    pairs = urllib.parse.parse_qsl(raw_body, keep_blank_values=True)
    single: dict[str, str] = {}
    multi: dict[str, list[str]] = {}
    for k, v in pairs:
        single[k] = v
        multi.setdefault(k, []).append(v)
    return single, multi


def create_oauth_router(oauth: McpOAuthManager, manager: MailManager) -> APIRouter:
    router = APIRouter(tags=["mcp-oauth"])

    def _render_interaction(
        request: Request,
        interaction: dict[str, Any],
        *,
        error: str = "",
        email_prefill: str = "",
        keep_scopes: Optional[list[str]] = None,
        keep_mode: str = "all",
        keep_groups: Optional[list[str]] = None,
        keep_accounts: Optional[list[str]] = None,
        keep_include_locked: bool = False,
    ) -> HTMLResponse:
        user = get_session_user_optional(request)
        csrf_token = secrets.token_urlsafe(24)
        if not user:
            html_str = render_login_page(
                uid=interaction["uid"],
                csrf_token=csrf_token,
                client_id=interaction["client_id"],
                client_name=interaction.get("client_name") or interaction["client_id"],
                error=error,
                email_prefill=email_prefill,
            )
        else:
            with manager.lock:
                locked_set = {g.name for g in manager.settings.custom_groups if g.locked}
                group_counts: dict[str, int] = {}
                accounts_data: list[dict[str, Any]] = []
                for acc in manager.accounts:
                    gname = acc.group_name or "未分组"
                    group_counts[gname] = group_counts.get(gname, 0) + 1
                    accounts_data.append(
                        {
                            "email": acc.email,
                            "group_name": gname,
                            "locked": gname in locked_set,
                        }
                    )
                groups_data = [
                    {"name": "未分组", "count": group_counts.get("未分组", 0), "locked": False}
                ]
                for g in manager.settings.custom_groups:
                    groups_data.append(
                        {"name": g.name, "count": group_counts.get(g.name, 0), "locked": g.locked}
                    )
            html_str = render_consent_page(
                uid=interaction["uid"],
                csrf_token=csrf_token,
                client_id=interaction["client_id"],
                client_name=interaction.get("client_name") or interaction["client_id"],
                admin_email=user["email"],
                requested_scopes=list(interaction.get("requested_scopes") or ["mail:read"]),
                groups=groups_data,
                accounts=accounts_data,
                error=error,
                keep_scopes=keep_scopes,
                keep_mode=keep_mode,
                keep_groups=keep_groups,
                keep_accounts=keep_accounts,
                keep_include_locked=keep_include_locked,
            )
        resp = _html_response(html_str, status_code=200)
        resp.set_cookie(
            key=OAUTH_CSRF_COOKIE,
            value=csrf_token,
            max_age=900,
            httponly=True,
            samesite="strict",
            secure=should_use_secure_cookie(request),
            path=OAUTH_INTERACTION_PATH,
        )
        return resp

    # ---- Well-Known Discovery Endpoints (RFC 9728 & RFC 8414) ----

    @router.get("/.well-known/oauth-protected-resource")
    @router.get("/.well-known/oauth-protected-resource/mcp")
    def oauth_protected_resource():
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        return JSONResponse(
            content=oauth.protected_resource_metadata(),
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    @router.get("/.well-known/oauth-authorization-server")
    @router.get("/.well-known/openid-configuration")
    def oauth_authorization_server():
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        return JSONResponse(
            content=oauth.authorization_server_metadata(),
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    @router.get("/oauth/jwks")
    def oauth_jwks():
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        return JSONResponse(
            content=oauth.jwks_document(),
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=3600"},
        )

    # ---- OAuth 2.1 Authorization Endpoint ----

    @router.get("/oauth/authorize")
    def oauth_authorize(request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        ip = get_client_ip(request)
        if oauth.rate_limiter.check("authorize", ip, config.mcp_oauth_rate_limit_per_min, 60.0):
            return _html_response(render_error_page("请求过于频繁", "请稍后再试。"), status_code=429)
        params = dict(request.query_params)
        try:
            interaction = oauth.validate_authorize_request(params)
        except _OAuthRedirectError as redir:
            return RedirectResponse(url=redir.build_redirect_url(), status_code=303)
        except ValueError as exc:
            # Unsafe/unregistered client_id or redirect_uri: NEVER redirect, show error page directly
            return _html_response(render_error_page("授权请求无效", str(exc)), status_code=400)
        return RedirectResponse(url=f"{OAUTH_INTERACTION_PATH}/{interaction['uid']}", status_code=303)

    # ---- Server-Rendered Interaction Pages (Login / Consent / Abort) ----

    @router.get("/oauth/interaction/{uid}")
    def oauth_interaction_view(uid: str, request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        interaction = oauth.storage.get_oauth_interaction(uid)
        if not interaction:
            return _html_response(
                render_error_page("授权请求已失效", "授权会话已过期或已处理，请回到原应用重新发起连接。"),
                status_code=400,
            )
        return _render_interaction(request, interaction)

    @router.post("/oauth/interaction/{uid}/login")
    async def oauth_interaction_login(uid: str, request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        single, _ = await _parse_form_dict(request)
        if not _verify_oauth_csrf(request, oauth, single.get("csrf", "")):
            return _html_response(render_error_page("请求无效", "页面已过期，请重新发起授权。"), status_code=403)
        interaction = oauth.storage.get_oauth_interaction(uid)
        if not interaction:
            return _html_response(render_error_page("授权请求已失效", "授权会话已过期，请重新发起连接。"), status_code=400)

        ip = get_client_ip(request)
        email = single.get("email", "").strip()
        password = single.get("password", "")
        try:
            login_rate_limiter.check(ip, email)
        except HTTPException as exc:
            return _render_interaction(request, interaction, error=str(exc.detail), email_prefill=email)

        if email != config.admin_email or not config.verify_admin_password(password):
            login_rate_limiter.record_failure(ip, email)
            manager.log_event("warn", "mcp_oauth", "login_denied", email or "unknown", "OAuth 授权页登录失败", {"ip": ip})
            return _render_interaction(request, interaction, error="管理员邮箱或密码错误", email_prefill=email)

        login_rate_limiter.clear(ip, email)
        token = create_access_token(email)
        resp = RedirectResponse(url=f"{OAUTH_INTERACTION_PATH}/{uid}", status_code=303)
        set_session_cookie(resp, token, request)
        return resp

    @router.post("/oauth/interaction/{uid}/switch")
    async def oauth_interaction_switch(uid: str, request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        single, _ = await _parse_form_dict(request)
        if not _verify_oauth_csrf(request, oauth, single.get("csrf", "")):
            return _html_response(render_error_page("请求无效", "页面已过期，请重新发起授权。"), status_code=403)
        resp = RedirectResponse(url=f"{OAUTH_INTERACTION_PATH}/{uid}", status_code=303)
        clear_session_cookie(resp, request)
        return resp

    @router.post("/oauth/interaction/{uid}/abort")
    async def oauth_interaction_abort(uid: str, request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        single, _ = await _parse_form_dict(request)
        if not _verify_oauth_csrf(request, oauth, single.get("csrf", "")):
            return _html_response(render_error_page("请求无效", "页面已过期，请重新发起授权。"), status_code=403)
        interaction = oauth.storage.get_oauth_interaction(uid)
        if not interaction or not oauth.storage.consume_oauth_interaction(uid):
            return _html_response(render_error_page("授权请求已失效", "授权会话已过期或已处理。"), status_code=400)
        manager.log_event("info", "mcp_oauth", "deny", interaction["client_id"], "管理员拒绝 OAuth 授权")
        url = build_callback_url(
            interaction["redirect_uri"],
            {
                "error": "access_denied",
                "error_description": "The user denied the request",
                **({"state": interaction["state"]} if interaction.get("state") else {}),
                "iss": oauth.issuer_url(),
            },
        )
        resp = RedirectResponse(url=url, status_code=303)
        resp.delete_cookie(OAUTH_CSRF_COOKIE, path=OAUTH_INTERACTION_PATH)
        return resp

    @router.post("/oauth/interaction/{uid}/confirm")
    async def oauth_interaction_confirm(uid: str, request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        single, multi = await _parse_form_dict(request)
        if not _verify_oauth_csrf(request, oauth, single.get("csrf", "")):
            return _html_response(render_error_page("请求无效", "页面已过期，请重新发起授权。"), status_code=403)
        interaction = oauth.storage.get_oauth_interaction(uid)
        if not interaction:
            return _html_response(render_error_page("授权请求已失效", "授权会话已过期或已处理。"), status_code=400)
        user = get_session_user_optional(request)
        if not user:
            return RedirectResponse(url=f"{OAUTH_INTERACTION_PATH}/{uid}", status_code=303)

        requested_scopes = list(interaction.get("requested_scopes") or ["mail:read"])
        picked_scopes = [s for s in multi.get("scope", []) if s in requested_scopes]
        scope_mode = single.get("scope_mode", "all")
        if scope_mode not in {"all", "groups", "accounts"}:
            scope_mode = "all"
        picked_groups = [g.strip() for g in multi.get("group", []) if g.strip()]
        picked_accounts = [a.strip() for a in multi.get("account", []) if a.strip()]
        include_locked = single.get("include_locked") == "1"

        if not picked_scopes:
            return _render_interaction(
                request,
                interaction,
                error="请至少勾选一项权限，或者点击「拒绝」。",
                keep_scopes=picked_scopes,
                keep_mode=scope_mode,
                keep_groups=picked_groups,
                keep_accounts=picked_accounts,
                keep_include_locked=include_locked,
            )
        if scope_mode == "groups" and not picked_groups:
            return _render_interaction(
                request,
                interaction,
                error="选择「按分组」时，请至少勾选一个分组。",
                keep_scopes=picked_scopes,
                keep_mode=scope_mode,
                keep_groups=picked_groups,
                keep_accounts=picked_accounts,
                keep_include_locked=include_locked,
            )
        if scope_mode == "accounts" and not picked_accounts:
            return _render_interaction(
                request,
                interaction,
                error="选择「按邮箱」时，请至少勾选一个邮箱。",
                keep_scopes=picked_scopes,
                keep_mode=scope_mode,
                keep_groups=picked_groups,
                keep_accounts=picked_accounts,
                keep_include_locked=include_locked,
            )

        # Atomic consume to prevent duplicate grant creation on double-click/replay
        if not oauth.storage.consume_oauth_interaction(uid):
            return _html_response(render_error_page("授权请求已失效", "请勿重复提交，请回到原应用查看连接状态。"), status_code=400)

        raw_code, authz = oauth.issue_authorization_code(
            interaction=interaction,
            granted_scopes=picked_scopes,
            scope_mode=scope_mode,
            allowed_groups=picked_groups if scope_mode == "groups" else [],
            allowed_accounts=picked_accounts if scope_mode == "accounts" else [],
            include_locked=include_locked,
        )
        manager.log_event(
            "info",
            "mcp_oauth",
            "grant",
            interaction["client_id"],
            "管理员批准 MCP OAuth 授权",
            {
                "authorization_id": authz["id"],
                "scopes": picked_scopes,
                "scope_mode": scope_mode,
                "allowed_groups": authz["allowed_groups"],
                "allowed_accounts_count": len(authz["allowed_accounts"]),
                "include_locked": include_locked,
            },
        )
        callback_url = build_callback_url(
            interaction["redirect_uri"],
            {
                "code": raw_code,
                **({"state": interaction["state"]} if interaction.get("state") else {}),
                "iss": oauth.issuer_url(),
            },
        )
        resp = RedirectResponse(url=callback_url, status_code=303)
        resp.delete_cookie(OAUTH_CSRF_COOKIE, path=OAUTH_INTERACTION_PATH)
        return resp

    # ---- OAuth 2.1 Token & Revocation Endpoints ----

    @router.options("/oauth/token")
    @router.options("/oauth/revoke")
    def oauth_cors_preflight():
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type",
            },
        )

    @router.post("/oauth/token")
    async def oauth_token(request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        ip = get_client_ip(request)
        if oauth.rate_limiter.check("token", ip, config.mcp_oauth_rate_limit_per_min, 60.0):
            return JSONResponse(
                status_code=429,
                content={"error": "temporarily_unavailable", "error_description": "Too many requests"},
                headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"},
            )
        single, _ = await _parse_form_dict(request)
        try:
            client = oauth.authenticate_token_client(request, single)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"error": "invalid_client", "error_description": str(exc.detail)}
            return JSONResponse(
                status_code=exc.status_code,
                content=detail,
                headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Access-Control-Allow-Origin": "*"},
            )

        grant_type = single.get("grant_type", "").strip()
        try:
            if grant_type == "authorization_code":
                token_payload = oauth.exchange_authorization_code(
                    client=client,
                    code=single.get("code", "").strip(),
                    redirect_uri=single.get("redirect_uri", "").strip(),
                    code_verifier=single.get("code_verifier", "").strip(),
                    resource=single.get("resource", "").strip(),
                )
            elif grant_type == "refresh_token":
                token_payload = oauth.exchange_refresh_token(
                    client=client,
                    refresh_token=single.get("refresh_token", "").strip(),
                    requested_scope=single.get("scope", "").strip(),
                    resource=single.get("resource", "").strip(),
                )
            else:
                raise _OAuthTokenError("unsupported_grant_type", f"Unsupported grant_type: {grant_type}")
        except _OAuthTokenError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"error": exc.error, "error_description": exc.description},
                headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Access-Control-Allow-Origin": "*"},
            )

        return JSONResponse(
            status_code=200,
            content=token_payload,
            headers={"Cache-Control": "no-store", "Pragma": "no-cache", "Access-Control-Allow-Origin": "*"},
        )

    @router.post("/oauth/revoke")
    async def oauth_revoke(request: Request):
        if not oauth.is_enabled():
            raise HTTPException(status_code=404, detail="MCP OAuth is disabled")
        ip = get_client_ip(request)
        if oauth.rate_limiter.check("revoke", ip, config.mcp_oauth_rate_limit_per_min, 60.0):
            return JSONResponse(
                status_code=429,
                content={"error": "temporarily_unavailable", "error_description": "Too many requests"},
                headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"},
            )
        single, _ = await _parse_form_dict(request)
        try:
            client = oauth.authenticate_token_client(request, single)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"error": "invalid_client", "error_description": str(exc.detail)}
            return JSONResponse(status_code=exc.status_code, content=detail, headers={"Cache-Control": "no-store"})
        oauth.revoke_token(client, single.get("token", "").strip())
        return Response(status_code=200, headers={"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"})

    # ---- Admin Management Endpoints (Web Session Only) ----

    @router.get("/api/mcp-oauth/settings")
    def get_mcp_oauth_settings(current_user: dict = Depends(get_current_user)) -> dict:
        return {"success": True, "message": "ok", "data": oauth.get_admin_settings()}

    @router.put("/api/mcp-oauth/settings")
    def save_mcp_oauth_settings(
        payload: McpOAuthSettingsPayload,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        try:
            updated = oauth.save_admin_settings(payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        manager.log_event(
            "info",
            "mcp_oauth",
            "settings",
            current_user["email"],
            "更新 MCP OAuth 设置",
            {
                "enabled": updated["enabled"],
                "public_url": updated["public_url"],
                "clients": [c["client_id"] for c in updated["clients"]],
            },
        )
        return {"success": True, "message": "MCP OAuth 设置已保存（立即生效）", "data": updated}

    @router.post("/api/mcp-oauth/inspect-client")
    def inspect_mcp_oauth_client(
        payload: InspectClientPayload,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        try:
            result = oauth.inspect_cimd_client(payload.client_id, proxy_id=payload.proxy_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"success": True, "message": "读取客户端元数据成功", "data": result}

    @router.get("/api/mcp-oauth/authorizations")
    def list_mcp_oauth_authorizations(current_user: dict = Depends(get_current_user)) -> dict:
        return {"success": True, "message": "ok", "data": {"items": oauth.storage.list_oauth_authorizations()}}

    @router.delete("/api/mcp-oauth/authorizations/{authz_id}")
    def revoke_mcp_oauth_authorization(
        authz_id: int,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        row = oauth.storage.find_oauth_authorization_by_id(authz_id)
        if not row or row["revoked_at"]:
            raise HTTPException(status_code=404, detail="授权不存在或已撤销")
        oauth.storage.revoke_oauth_grant(row["grant_id"], reason="user")
        manager.log_event(
            "warn",
            "mcp_oauth",
            "revoke",
            row["client_id"],
            "管理员撤销 MCP OAuth 授权",
            {"authorization_id": authz_id},
        )
        return {"success": True, "message": "授权已立即撤销", "data": {}}

    return router
