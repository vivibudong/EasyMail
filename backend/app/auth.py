from __future__ import annotations

import datetime as dt

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import config

security = HTTPBearer(auto_error=False)
SESSION_COOKIE_NAME = "em_session"
CSRF_HEADER_NAME = "X-EasyMail"
CSRF_HEADER_VALUE = "1"


def should_use_secure_cookie(request: Request | None = None) -> bool:
    mode = (config.cookie_secure_mode or "auto").lower()
    if mode == "true":
        return True
    if mode == "false":
        return False
    if config.public_url.lower().startswith("https://"):
        return True
    if request is not None:
        if request.url.scheme.lower() == "https":
            return True
        if request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https":
            return True
    return False


def create_access_token(email: str) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": email,
        "role": "admin",
        "se": int(config.session_epoch),
        "iat": now,
        "exp": now + dt.timedelta(hours=config.token_expire_hours),
    }
    return jwt.encode(payload, config.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, config.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录状态无效或已过期",
        ) from exc
    token_epoch = payload.get("se")
    if token_epoch is None or int(token_epoch) != int(config.session_epoch):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录状态已失效，请重新登录",
        )
    return payload


def set_session_cookie(response: Response, token: str, request: Request | None = None) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max(3600, int(config.token_expire_hours) * 3600),
        httponly=True,
        samesite="lax",
        secure=should_use_secure_cookie(request),
        path="/",
    )


def clear_session_cookie(response: Response, request: Request | None = None) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=should_use_secure_cookie(request),
        path="/",
    )


def get_session_user_optional(request: Request) -> dict | None:
    raw = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    if not raw:
        return None
    try:
        payload = decode_token(raw)
    except HTTPException:
        return None
    subject = payload.get("sub")
    if subject != config.admin_email:
        return None
    return {"email": subject, "role": payload.get("role", "admin")}


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> dict:
    via_cookie = False
    raw_token = ""
    if credentials is not None:
        if credentials.scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="登录凭证格式错误",
            )
        raw_token = credentials.credentials.strip()
    else:
        raw_token = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
        via_cookie = bool(raw_token)

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少登录凭证",
        )

    payload = decode_token(raw_token)
    subject = payload.get("sub")
    if subject != config.admin_email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="当前账号无权访问",
        )

    # Enforce custom header CSRF check on all cookie-authenticated state-changing requests
    if via_cookie and request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get(CSRF_HEADER_NAME) != CSRF_HEADER_VALUE:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"缺少防 CSRF 请求头 {CSRF_HEADER_NAME}",
            )

    return {"email": subject, "role": payload.get("role", "admin")}
